import "@fontsource-variable/archivo"
import "@fontsource-variable/jetbrains-mono"
import { createRoot } from "react-dom/client"
import App from "./App"

const stored = localStorage.getItem("ar-theme")
const theme =
  stored ??
  (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")
document.documentElement.dataset.theme = theme

createRoot(document.getElementById("root")!).render(<App />)