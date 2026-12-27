/** Static export so the same build serves the web PWA and the Capacitor Android shell. */
// NEXT_PUBLIC_* values are baked in at BUILD time. Refuse to ship a hosted build that would call localhost.
const apiBase = process.env.NEXT_PUBLIC_API_BASE || "";
if (process.env.VERCEL || process.env.NEXT_PUBLIC_ENV === "production") {
  if (!apiBase || apiBase.includes("localhost") || apiBase.includes("127.0.0.1")) {
    throw new Error("NEXT_PUBLIC_API_BASE must be set to the deployed API, e.g. https://<api-host>/api/v1 (got: " + (apiBase || "unset") + ")");
  }
  if (!/\/api\/v1\/?$/.test(apiBase)) {
    throw new Error("NEXT_PUBLIC_API_BASE must end with /api/v1 (got: " + apiBase + ")");
  }
}
const nextConfig = { output: "export", images: { unoptimized: true }, trailingSlash: true, reactStrictMode: true };
export default nextConfig;
