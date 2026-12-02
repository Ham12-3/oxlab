export default {
  output: "standalone",
  poweredByHeader: false,
  async rewrites() {
    return [{ source: "/v1/:path*", destination: "http://api:8000/v1/:path*" }];
  },
};
