import { AloneRouter } from "../index.js"

const message = process.argv.slice(2).join(" ") || "What is 2 + 2?"

const router = await AloneRouter.init()

router.chat(message, {
  onEvent: ev => {
    switch (ev.type) {
      case "delegation_sent":
        console.error(`[delegation] ${(ev.data as { reason?: string }).reason ?? "sent"}`)
        break
      case "delegation_result":
        console.error(`[delegation] result: ${(ev.data as { summary?: string }).summary ?? ""}`)
        break
      case "cost_update":
        console.error(`[cost] ${JSON.stringify(ev.data)}`)
        break
    }
  },
}).then(res => {
  console.log(res.text)
  console.error(router.costTracker.breakdown())
  return router.stop()
})
