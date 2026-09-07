/** @type {import('next').NextConfig} */
const nextConfig = {
  typescript: {
    ignoreBuildErrors: true,
  },
  images: {
    unoptimized: true,
  },
  // Permite acceder al servidor de dev desde otros dispositivos de la red local
  // (HMR/websocket). Agregar aca cualquier host/IP desde el que se abra la app.
  allowedDevOrigins: ["*"],
}

export default nextConfig
