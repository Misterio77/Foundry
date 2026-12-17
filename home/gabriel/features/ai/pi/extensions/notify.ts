import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { basename } from "node:path";

function excerpt(text: string) {
  const chars = Array.from(text.replace(/\s+/g, " ").trim());
  const preview =
    chars.length > 180 ? `${chars.slice(0, 179).join("")}…` : chars.join("");
  return preview
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

export default function notify(pi: ExtensionAPI) {
  let body = "";
  pi.on("agent_end", ({ messages }) => {
    const reply = messages.findLast((message) => message.role === "assistant");
    const text = reply?.content
      .flatMap((block) => (block.type === "text" ? [block.text] : []))
      .join(" ");
    body = excerpt(text ?? "");
  });

  pi.on("agent_settled", async ({ aborted }, ctx) => {
    if (aborted || ctx.mode !== "tui" || !process.env.DBUS_SESSION_BUS_ADDRESS)
      return;

    const session = pi.getSessionName() || basename(ctx.cwd);
    await pi.exec(
      "notify-send",
      ["-a", "Pi", "--", `Pi: ${session}`, body || "Ready for input"],
      { timeout: 2000 },
    );
  });
}
