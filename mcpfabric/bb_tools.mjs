import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";

const url = new URL(process.env.BB_MCP_URL || "http://[::1]:3000/bb-mcp");
const client = new Client({ name: "dsh-bb-tools", version: "1.0.0" });
await client.connect(new StreamableHTTPClientTransport(url));
const { tools } = await client.listTools();
for (const tool of tools) {
  const keys = Object.keys(tool.inputSchema?.properties ?? {});
  console.log(tool.name + "(" + keys.join(", ") + "): " + (tool.description ?? "").slice(0, 110));
}
await client.close();
