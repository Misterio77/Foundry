import { execFile } from "node:child_process";
import { stat } from "node:fs/promises";
import { homedir } from "node:os";
import { resolve } from "node:path";
import { promisify } from "node:util";
import type {
  ExtensionAPI,
  ExtensionContext,
} from "@earendil-works/pi-coding-agent";
import { Type } from "typebox";

const run = promisify(execFile);
const name = "read_audio";
const maxSeconds = 300;

function supported(model: ExtensionContext["model"]) {
  return model?.provider === "openai-codex" && model.id === "gpt-6.3-astra";
}

export default function (pi: ExtensionAPI) {
  // Store only text in Pi's transcript. Bound the audio replayed on each request.
  const clips = new Map<string, string>();
  function select(model: ExtensionContext["model"]) {
    const active = pi.getActiveTools().filter((tool) => tool !== name);
    if (supported(model)) active.push(name);
    else clips.clear();
    pi.setActiveTools(active);
  }
  pi.on("session_start", (_, ctx) => {
    clips.clear();
    select(ctx.model);
  });
  pi.on("model_select", (event) => select(event.model));

  pi.registerTool({
    name,
    label: "Read audio",
    defaultActive: false,
    exposure: "model-only",
    description:
      "Listen to local audio or a video's first audio track. Sends up to 300 seconds to Astra. Only the last two clips stay attached; read longer recordings in successive turns.",
    parameters: Type.Object({
      path: Type.String(),
      start: Type.Optional(
        Type.Number({
          minimum: 0,
          description: "Start in seconds (default 0)",
        }),
      ),
      duration: Type.Optional(
        Type.Number({
          exclusiveMinimum: 0,
          maximum: maxSeconds,
          description: "Seconds to read (default 300)",
        }),
      ),
    }),
    async execute(id, params, signal, _, ctx) {
      if (!supported(ctx.model))
        throw new Error("Select openai-codex/gpt-6.3-astra first");
      const path = resolve(
        ctx.cwd,
        params.path.replace(/^@/, "").replace(/^~\//, `${homedir()}/`),
      );
      if (!(await stat(path)).isFile())
        throw new Error("Expected a local file");
      const start = params.start ?? 0;
      const duration = params.duration ?? maxSeconds;
      const { stdout } = await run(
        "ffmpeg",
        [
          "-nostdin",
          "-v",
          "error",
          "-protocol_whitelist",
          "file",
          "-ss",
          String(start),
          "-i",
          path,
          "-t",
          String(duration),
          "-map",
          "0:a:0",
          "-map_metadata",
          "-1",
          "-ac",
          "1",
          "-ar",
          "16000",
          "-c:a",
          "pcm_s16le",
          "-f",
          "wav",
          "pipe:1",
        ],
        {
          signal,
          encoding: "buffer",
          timeout: 60000,
          maxBuffer: 10 * 1024 * 1024,
        },
      );
      if (stdout.length <= 80) throw new Error("No audio at this offset");
      // Responses strips Pi's |item_id suffix from tool call IDs.
      clips.set(
        id.split("|")[0],
        `data:audio/wav;base64,${stdout.toString("base64")}`,
      );
      if (clips.size > 2) clips.delete(clips.keys().next().value!);
      return {
        content: [
          {
            type: "text",
            text: `Read ${path} from ${start}s for up to ${duration}s. If audio is absent, read it again.`,
          },
        ],
        details: undefined,
      };
    },
  });

  pi.on("before_provider_request", ({ payload }, ctx) => {
    if (!supported(ctx.model) || !clips.size) return;
    const body = payload as { model: string; input: Record<string, unknown>[] };
    if (body.model !== ctx.model?.id || !Array.isArray(body.input)) return;
    const input = body.input.map((item) => {
      if (
        item.type !== "function_call_output" ||
        typeof item.call_id !== "string"
      )
        return item;
      const audio_url = clips.get(item.call_id);
      if (!audio_url || typeof item.output !== "string") return item;
      return {
        ...item,
        output: [
          { type: "input_text", text: item.output },
          { type: "input_audio", audio_url },
        ],
      };
    });
    return { ...body, input };
  });
}
