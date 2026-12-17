import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { basename } from "node:path";

export default function notify(pi: ExtensionAPI) {
  pi.on("agent_settled", async ({ aborted }, ctx) => {
    if (aborted || ctx.mode !== "tui" || !process.env.DBUS_SESSION_BUS_ADDRESS)
      return;

    const title = pi.getSessionName() || basename(ctx.cwd);
    await pi.exec(
      "notify-send",
      ["-a", "Pi", "--", `${title}: ready for input`],
      {
        timeout: 2000,
      },
    );
  });
}
