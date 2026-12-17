import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./app/App.tsx";
import { OidcAuthClient } from "./features/auth/authClient.ts";
import { createUserManagerSettings, readOidcConfig } from "./features/auth/oidcConfig.ts";
import "./index.css";

const root = document.getElementById("root");
if (!root) throw new Error("Missing #root element");

const authClient = new OidcAuthClient(
  createUserManagerSettings(readOidcConfig(import.meta.env), window.location.origin),
);

createRoot(root).render(
  <StrictMode>
    <App authClient={authClient} />
  </StrictMode>,
);
