"""Живой показ репликации, аварийного и планового переключения Patroni."""
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
API = "http://127.0.0.1:5050/api/entries"
PATRONI = {f"patroni-{n}": f"http://127.0.0.1:{8007+n}" for n in range(1, 4)}


def compose(*args):
    return subprocess.check_output(
        ["docker", "compose", "--progress", "quiet", *args], cwd=ROOT, text=True,
        stderr=subprocess.STDOUT, timeout=60,
    ).strip()


def request(url, data=None):
    with urlopen(url, data=data, timeout=4) as response:
        return json.load(response)


def wait_for(description, check, timeout=60):
    deadline = time.monotonic() + timeout
    error = ""
    while time.monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except (URLError, OSError) as exc:
            error = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f"Таймаут — {description}. {error}")


def cluster():
    members = request(PATRONI["patroni-1"] + "/cluster")["members"]
    leaders = [m["name"] for m in members if m["role"] == "leader" and m["state"] == "running"]
    replicas = [m["name"] for m in members if m["role"] == "replica" and m["state"] == "streaming"]
    if len(leaders) == 1 and len(replicas) == 2:
        return leaders[0], replicas


def write(label):
    data = urlencode({"destination": "Казань", "title": label}).encode()
    result = request(API, data)
    if result["is_replica"] or result["write_port"] != 5432:
        raise RuntimeError(f"Неверный маршрут записи: {result}")
    return result


def read_both(entries, primary_ip):
    seen = set()

    def read():
        result = request(API)
        if result["is_replica"] and result["read_port"] == 5433 and result["server"] != primary_ip:
            rows = {row["id"]: row["title"] for row in result["entries"]}
            if all(rows.get(row["id"]) == row["title"] for row in entries):
                seen.add(result["server"])
        return len(seen) == 2

    wait_for("чтение тех же записей с обеих реплик", read)
    print(f"  GET  5433 → {', '.join(sorted(seen))}   is_replica=true   id={[e['id'] for e in entries]}")


def switch(mode, old, target, previous):
    print(f"\n{mode} · текущий лидер {old}", flush=True)
    since = datetime.now(timezone.utc).isoformat()
    started = time.monotonic()
    try:
        if mode == "failover":
            print(f"  docker compose kill {old} — ждём выборов и переключения HAProxy", flush=True)
            compose("kill", old)
        else:
            print(f"  POST /switchover   {old} → {target}", flush=True)
            # Patroni может ожидать смену лидера прямо в HTTP-запросе.
            with urlopen(PATRONI[old] + "/switchover",
                         data=json.dumps({"leader": old, "candidate": target}).encode(),
                         timeout=45) as response:
                print(" ", response.read().decode().strip())

        def write_on_new_primary():
            result = write(f"{mode}-{uuid4().hex[:8]}")
            if result["server"] != previous["server"]:
                return result

        result = wait_for("первый подтверждённый POST на новом primary", write_on_new_primary)
        elapsed = time.monotonic() - started
        print(f"  POST 5432 → {result['server']}   id={result['entry']['id']}   восстановление {elapsed:.1f} с")
    finally:
        if mode == "failover":
            compose("start", old)

    def returned():
        state = cluster()
        if state and old in state[1] and (not target or state[0] == target):
            return state

    leader, replicas = wait_for("возврат бывшего primary в streaming", returned)
    print(f"  Leader {leader}   Streaming {', '.join(replicas)}")
    read_both([previous["entry"], result["entry"]], result["server"])

    def evidence():
        lines = compose("logs", "--no-color", "--since", since, old).splitlines()
        return next((line for line in reversed(lines) if "following a leader" in line and leader in line), None)

    print(wait_for("сообщение Patroni о возвращении узла", evidence, timeout=25))
    return leader, result


def main():
    start = time.monotonic()
    initial, replicas = wait_for("один лидер и две реплики streaming", cluster)
    print("1. Запись через primary и чтение той же метки с обеих реплик")
    marker = f"demo-{uuid4().hex[:8]}"
    first = wait_for("POST через HAProxy", lambda: write(marker))
    print(f"  POST 5432 → {first['server']}   is_replica=false   id={first['entry']['id']}   {marker}")
    read_both([first["entry"]], first["server"])
    print("\n2. Patroni и кворум etcd")
    print(f"  Leader {initial}   Streaming {', '.join(replicas)}")
    print(compose("exec", "-T", "etcd-1", "etcdctl", "--endpoints=etcd-1:2379,etcd-2:2379,etcd-3:2379",
                  "endpoint", "health"))
    print("\n3. Версии работающих компонентов")
    print(compose("exec", "-T", initial, "postgres", "--version"))
    print(compose("exec", "-T", initial, "patroni", "--version"))
    print(compose("exec", "-T", "etcd-1", "etcd", "--version").splitlines()[0])
    print(compose("exec", "-T", "haproxy", "haproxy", "-v").splitlines()[0])
    print("\n4. Смена лидера. Время от команды до первого успешного POST на новом узле")
    new, second = switch("failover", initial, None, first)
    _, last = switch("switchover", new, initial, second)
    print("\nИтог. Обе реплики видят все три записи")
    read_both([first["entry"], second["entry"], last["entry"]], last["server"])
    print(f"Готово за {time.monotonic() - start:.1f} с")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.output)
