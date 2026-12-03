import { NextRequest } from "next/server";

function getUpstreamBaseUrl(): string | null {
  const configured = process.env.URBANIX_API_BASE_URL;
  if (!configured || !configured.trim()) return null;
  return configured.trim().replace(/\/+$/, "");
}

const ALLOWED_PREFIXES = ["health", "api/"];

async function proxyRequest(
  req: NextRequest,
  context: { params: Promise<{ path: string[] }> }
): Promise<Response> {
  const { path } = await context.params;
  const joinedPath = path.join("/");

  if (!ALLOWED_PREFIXES.some((prefix) => joinedPath === prefix.replace(/\/$/, "") || joinedPath.startsWith(prefix))) {
    return Response.json(
      { detail: "Unsupported proxy path" },
      { status: 400 }
    );
  }

  const upstreamBase = getUpstreamBaseUrl();
  if (!upstreamBase) {
    return Response.json(
      { detail: "Server configuration error: URBANIX_API_BASE_URL is not configured." },
      { status: 500 }
    );
  }
  const search = req.nextUrl.search;
  const targetUrl = `${upstreamBase}/${joinedPath}${search}`;

  const headers = new Headers();
  const forwardHeaders = ["authorization", "content-type", "accept"];
  for (const key of forwardHeaders) {
    const val = req.headers.get(key);
    if (val) headers.set(key, val);
  }

  const init: RequestInit = {
    method: req.method,
    headers,
    cache: "no-store",
  };

  if (req.method !== "GET" && req.method !== "HEAD") {
    const body = await req.arrayBuffer();
    if (body.byteLength > 0) {
      init.body = body;
    }
  }

  try {
    const upstream = await fetch(targetUrl, init);
    const responseHeaders = new Headers();

    const copyHeaders = [
      "content-type",
      "content-disposition",
      "cache-control",
      "www-authenticate",
    ];
    for (const key of copyHeaders) {
      const val = upstream.headers.get(key);
      if (val) responseHeaders.set(key, val);
    }

    return new Response(upstream.body, {
      status: upstream.status,
      statusText: upstream.statusText,
      headers: responseHeaders,
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Upstream request failed";
    return Response.json(
      { detail: `Failed to reach Urbanix backend: ${message}` },
      { status: 502 }
    );
  }
}

export const GET = proxyRequest;
export const POST = proxyRequest;
export const PATCH = proxyRequest;
export const PUT = proxyRequest;
export const DELETE = proxyRequest;
