// Stage 2 same-origin Vite dev proxy configuration for cookie-based auth.
// React UI pages and components are deferred to Stage 6.

export default {
  server: {
    host: "localhost",
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: false,
      },
    },
  },
};
