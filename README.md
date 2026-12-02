> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 景区索道巡检用语规整

索道检修领班用它处理索道巡检缺陷描述，输出保留否定语义的巡检条目定位。否定只作用于被点名的故障词，在句中标点或转折词处收口；被否词在召回前剥离，不改变真实缺陷的入选位次。检修区段改词后撤回签发依据存疑的巡检卡。

## 终端演示

```sh
PYTHONPATH=src python3 -m liftlex demo
python3 -m unittest -v
PYTHONPATH=src python3 -m liftlex seed
PYTHONPATH=src python3 -m liftlex locate-check sample_data/request.json
PYTHONPATH=src python3 -m liftlex status
```

`demo` 在临时库跑完初始发布、增量、降级、回滚和复查。`seed`、`publish`、`locate-check` 与 `status` 则共享 `--db` 所指的 SQLite 台账，进程重启可继续使用。首次样本发布的预期版本为 0；同一个导入命令可以重复执行。

## 本机 API

```sh
docker compose up -d --build --wait
docker compose exec -T app python3 -m liftlex seed
curl -s http://127.0.0.1:18361/healthz
curl -s http://127.0.0.1:18361/routes
curl -s http://127.0.0.1:18361/api/locate-check \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer liftlex-replay-local' \
  --data-binary @sample_data/request.json
docker compose down
```

如需更换本机监听端口，启动 Compose 时设置 `HTTP_PORT`。CLI 可用 `--db` 指定台账位置。

`sample_data/field_inspection_cards.json` 保存可重放的台账变更和查询请求。服务应答包含发布版本、各模块所用配置、结果和降级原因。业务字段见 [接口与数据契约](docs/SPEC.md)，业务规则与单独的回归测试见 [规则和回归索引](docs/DEPTH.md)。
