import { createClient, type InsForgeClient } from "@insforge/sdk";

const baseUrl = process.env.NEXT_PUBLIC_INSFORGE_URL ?? "";
const anonKey = process.env.NEXT_PUBLIC_INSFORGE_ANON_KEY ?? "";

/** InsForge is optional: without NEXT_PUBLIC_INSFORGE_URL the app runs in local mode (no login). */
export const insforgeEnabled = baseUrl.trim().length > 0;

let client: InsForgeClient | null = null;

/** Browser-only InsForge client (auth, realtime). Returns null in local mode or on the server. */
export function getInsforge(): InsForgeClient | null {
  if (!insforgeEnabled || typeof window === "undefined") return null;
  if (!client) {
    client = createClient({ baseUrl, anonKey });
  }
  return client;
}

/** Access token to send to the FastAPI backend as `Authorization: Bearer <token>`. */
export async function getAccessToken(): Promise<string | null> {
  const insforge = getInsforge();
  if (!insforge) return null;
  try {
    return await insforge.getHttpClient().getValidAccessToken();
  } catch {
    return null;
  }
}
