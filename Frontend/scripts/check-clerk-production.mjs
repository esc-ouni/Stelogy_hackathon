const prefix = "pk_live_";
const key = process.env.VITE_CLERK_PUBLISHABLE_KEY || "";
if (!key.startsWith(prefix) || key.length === prefix.length) {
  throw new Error("Set VITE_CLERK_PUBLISHABLE_KEY to a Clerk Production pk_live_ key in Extra/production/.env.");
}

// Clerk encodes the Frontend API hostname followed by a dollar sign.
const frontendApi = Buffer.from(key.slice(prefix.length), "base64").toString();
const issuer = process.env.CLERK_ISSUER?.replace(/\/$/, "");
if (!/^[a-z0-9.-]+\$$/i.test(frontendApi) || issuer !== `https://${frontendApi.slice(0, -1)}`) {
  throw new Error("CLERK_ISSUER must be the HTTPS Frontend API URL for the Clerk Production publishable key.");
}
