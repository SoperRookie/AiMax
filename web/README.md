# AvMax Web

The Web workspace uses the existing AvMax agent loop and JSONL event stream. It does not implement workflow decisions in the browser.

From the `AvMax` repository root, create the private local agent configuration once:

```bash
cp configs/agent.example.yaml configs/agent.local.yaml
```

```bash
cd web
npm install
npm run dev
```

Or from the repository root:

```bash
./avmax web
```

The default address is `http://127.0.0.1:4173`. Override it with `AVMAX_WEB_HOST` and `AVMAX_WEB_PORT`.

Production mode:

```bash
cd web
npm run build
cd ..
./avmax web start
```

Agent credentials continue to come from AvMax environment variables or `configs/agent.local.yaml`.
