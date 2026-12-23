import { connection } from "next/server";

// Liveness of the web server only; it deliberately does not call the API.
export async function GET() {
  await connection();
  return Response.json({ status: "ok" }, { headers: { "Cache-Control": "no-store" } });
}
