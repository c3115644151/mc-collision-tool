import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
const client = new Client({ name: "schema", version: "1.0.0" });
await client.connect(new StreamableHTTPClientTransport(new URL("http://[::1]:3000/bb-mcp")));
const { tools } = await client.listTools();
const tool = tools.find(t => t.name === "set_camera_angle");
console.log(JSON.stringify(tool.inputSchema, null, 1).slice(0, 1200));
await client.close();
