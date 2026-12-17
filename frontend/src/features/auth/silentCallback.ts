/**
 * Entry point of silent-callback.html, loaded by oidc-client-ts in a hidden iframe
 * during a silent sign-in. It hands the result (code or error) to the parent page.
 */

import { UserManager } from "oidc-client-ts";

import { createUserManagerSettings, readOidcConfig } from "./oidcConfig.ts";

const settings = createUserManagerSettings(readOidcConfig(import.meta.env), window.location.origin);
void new UserManager(settings).signinSilentCallback();
