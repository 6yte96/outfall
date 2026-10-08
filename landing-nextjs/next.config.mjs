/** @type {import('next').NextConfig} */
const nextConfig = {
  // Static export so the landing page can be served from GitHub Pages, S3, or
  // any CDN with no Node runtime. Matches the repo's no-build-step philosophy for
  // the Python package itself.
  output: "export",
  images: { unoptimized: true },
  trailingSlash: true,
};

export default nextConfig;