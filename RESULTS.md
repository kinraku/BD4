# Лабораторная №4 · контрольный прогон 14 декабря 2026 года

После аварийного переключения запись восстановилась за 25,8 с, после планового — за 6,1 с. Обе реплики вернули записи 265, 298 и 331. В журнале каждого бывшего лидера есть подтверждение возврата в качестве реплики.

Команда для повторения

```bash
python3 -u ~/labs/BD/BD4/demo.py
```

Вывод терминала

```text
1. Запись через primary и чтение той же метки с обеих реплик
  POST 5432 → 172.19.0.5   is_replica=false   id=265   demo-ffcc473c
  GET  5433 → 172.19.0.6, 172.19.0.7   is_replica=true   id=[265]

2. Patroni и кворум etcd
  Leader patroni-1   Streaming patroni-2, patroni-3
etcd-2:2379 is healthy: successfully committed proposal: took = 4.754459ms
etcd-3:2379 is healthy: successfully committed proposal: took = 5.012042ms
etcd-1:2379 is healthy: successfully committed proposal: took = 4.939625ms

3. Версии работающих компонентов
postgres (PostgreSQL) 17.6 (Debian 17.6-2.pgdg12+1)
patroni 4.0.6
etcd Version: 3.5.17
HAProxy version 3.2.6-81568b2 2025/10/03 - https://haproxy.org/

4. Смена лидера. Время от команды до первого успешного POST на новом узле

failover · текущий лидер patroni-1
  docker compose kill patroni-1 — ждём выборов и переключения HAProxy
  POST 5432 → 172.19.0.6   id=298   восстановление 25.8 с
  Leader patroni-3   Streaming patroni-1, patroni-2
  GET  5433 → 172.19.0.5, 172.19.0.7   is_replica=true   id=[265, 298]
lab4-patroni-1  | 2026-12-14 18:45:53,042 INFO: no action. I am (patroni-1), a secondary, and following a leader (patroni-3)

switchover · текущий лидер patroni-3
  POST /switchover   patroni-3 → patroni-1
  Successfully switched over to "patroni-1"
  POST 5432 → 172.19.0.5   id=331   восстановление 6.1 с
  Leader patroni-1   Streaming patroni-2, patroni-3
  GET  5433 → 172.19.0.6, 172.19.0.7   is_replica=true   id=[298, 331]
lab4-patroni-3  | 2026-12-14 18:46:02,887 INFO: no action. I am (patroni-3), a secondary, and following a leader (patroni-1)

Итог. Обе реплики видят все три записи
  GET  5433 → 172.19.0.6, 172.19.0.7   is_replica=true   id=[265, 298, 331]
Готово за 44.9 с
```
