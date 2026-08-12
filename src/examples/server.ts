import { AloneRouter } from "../index.js"
import { LlmGateway } from "../server/gateway.js"

const port = Number(process.env.PORT ?? 8787)
const router = await AloneRouter.init()
const gateway = new LlmGateway(router, {
  port,
  authToken: process.env.API_KEY || undefined,
})

await gateway.start()
console.error(`[alone-router] gateway on ${gateway.url}`)
console.error(`  OpenAI-compatible:    POST /v1/chat/completions`)
console.error(`  Anthropic-compatible: POST /v1/messages`)
console.error(`  Models:               GET /v1/models`)
console.error(`  Health:               GET /health`)

for (const sig of ["SIGINT", "SIGTERM"] as const) {
  process.on(sig, async () => {
    await gateway.close()
    await router.stop()
    process.exit(0)
  })
}
