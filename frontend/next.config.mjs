/** Static export so the same build serves the web PWA and the Capacitor Android shell. */
const nextConfig = { output: "export", images: { unoptimized: true }, trailingSlash: true, reactStrictMode: true };
export default nextConfig;
