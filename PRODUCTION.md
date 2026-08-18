# invoice-processing-agent

AI agent for invoice data extraction and processing

## Quick Start

```bash
npm install
cp .env.example .env
# Edit .env with your credentials
npm run dev
```

## Environment Variables

| Variable | Required |
|----------|----------|
| `OPENAI_API_KEY` | Required |

Copy `.env.example` to `.env` and fill in values.


## Tools

- **extract_invoice** — Extract fields from invoice text
- **validate_invoice** — Validate invoice data for completeness

## Docker

```bash
docker build -t invoice-processing-agent .
docker run -p 8080:8080 --env-file .env invoice-processing-agent
```

## Health Check

```bash
curl http://localhost:8080/health
```

## API

Connect via MCP protocol:
- **SSE endpoint:** `http://localhost:8080/sse`
- **Message endpoint:** `http://localhost:8080/message`

## License

MIT
