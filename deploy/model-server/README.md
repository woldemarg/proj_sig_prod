# Model server

Both open models of the stack on one GPU machine, each user with their own key. Written for a DGX Spark (arm64, 128 GB
shared between the processor and the GPU); the images are published for amd64 too.

| Route | Model | Behind it |
|---|---|---|
| `POST /embed/v1/embeddings` | `Qwen/Qwen3-Embedding-0.6B` (also `qwen3-embed`) | vLLM, float32 |
| `POST /gliner`, `GET /gliner/v1/ready` | `urchade/gliner_multi-v2.1` | `gliner.serve`, float32 |
| `GET /health` | none, and no key | the gateway |

Any other path is 404, and a missing or wrong key is 401. The gateway listens on `127.0.0.1:8080` only; Tailscale Serve
gives it HTTPS inside the private network. Both model containers have no route out. The machine's own accounts are
trusted: one of them may reach a model container at its address, past the gateway and its users' keys. The embeddings
server then still asks for a key, the gateway's own (`BACKEND_KEY` in `.env`); `gliner.serve` has no option for one.

## Deploy

On the machine: an NVIDIA driver, Docker with the NVIDIA container runtime, Compose 2.30 or newer, Tailscale, and about
60 GB of disk. Copy or clone the repository, then:

```bash
cd deploy/model-server && chmod 700 .
./make-keys.sh user1 user2 user3     # prints each user's key once
docker compose up -d --build         # the first build downloads the images and the models
docker compose ps                    # wait until all three are healthy
```

The models' images have not run on a GPU yet. On the first run:

- **Packages:** read the versions of `ray`, `transformers`, `sentencepiece` and `protobuf` in the `gliner` container that
  worked (`docker compose exec gliner pip freeze`) and pin them in the `Dockerfile`, so that a rebuild installs the same.
- **vLLM's window:** set `--max-model-len` in `compose.yaml` above the longest text the stack sends, in tokens; without
  it vLLM plans its memory for the model's whole window. The stack's own server cuts a text at 1,024 tokens.
- **A smaller card:** 15% of its memory may not hold the model; raise `--gpu-memory-utilization` if `embed` does not
  start.

Give each user their key through a password manager, not by email or chat. `.env` and `nginx/keys.map` hold the keys and
are never committed.

Test on the machine:

```bash
read -rs KEY    # paste one user's key
curl -s http://127.0.0.1:8080/health
curl -s http://127.0.0.1:8080/embed/v1/embeddings -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"model":"qwen3-embed","input":["hello"]}' | head -c 200
curl -s http://127.0.0.1:8080/gliner -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"text":"Taras works in Kyiv","labels":["person","location"],"threshold":0.5}'
```

Then publish it to the private network, never with `tailscale funnel`, which is the public internet:

```bash
sudo tailscale serve --bg 8080
sudo tailscale serve status          # https://<host>.<tailnet>.ts.net
```

If the machine is on Wi-Fi, turn its power saving off, or it drops off the network when idle: put `[connection]` and
`wifi.powersave = 2` on two lines of `/etc/NetworkManager/conf.d/wifi-powersave-off.conf`, then
`sudo systemctl restart NetworkManager`.

## Use from the stack

In the stack's `.env`, with the user's own key in both places:

```bash
IG_EMBEDDER=qwen3
IG_EXTRACTOR=multilingual
IG_EMBEDDER_URL=https://<host>.<tailnet>.ts.net/embed/v1
IG_EXTRACTOR_URL=https://<host>.<tailnet>.ts.net/gliner
IG_EMBEDDER_KEY=<key>
IG_EXTRACTOR_KEY=<key>
```

## Operate

- **Add or remove one user:** edit `nginx/keys.map` (`"Bearer <key>" name;`, a key from `openssl rand -hex 24`), then
  `docker compose exec gateway nginx -t && docker compose exec gateway nginx -s reload`.
- **Replace every user's key:** run `make-keys.sh` again with all the names, then reload the gateway as above; the models
  keep running. To replace the gateway's own key to the embeddings server too, delete `.env` before the script and run
  `docker compose up -d --force-recreate` after it.
- **After a user's key changes:** the stack reads its keys at start, so put the new one in both places of its `.env` and
  run `up` again. Until then its extraction jobs wait in the queue. A document whose embedding meets the old key fails:
  retry it (`POST /v1/corpora/{corpus_id}/documents/{document_id}:retry`).
- **Who called:** `docker compose logs gateway`; `key_user` is the key's owner and `ts_user` the Tailscale account.
- **Limits per user:** 20 embedding requests a second and 200 GLiNER requests a second, then 429, after which the
  stack tries again. Both are in `nginx/default.conf.template`; recreate the gateway after a change.
- **Memory:** vLLM takes 15% of the GPU's memory (`--gpu-memory-utilization`), and GLiNER sizes its batches to 10% of
  what is free at start (`--target-memory-fraction`), in `compose.yaml`. Lower them if other work needs the memory.
- **Stop:** `docker compose down`, and `sudo tailscale serve reset`, which removes every address the machine serves.
