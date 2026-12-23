import { authenticatedFetch, authenticatedKeepalivePut } from '../auth/authClient';
import type { components, paths } from './schema.generated';

export type ApiPath = keyof paths;
export type ApiSchema<Name extends keyof components['schemas']> = components['schemas'][Name];

export interface JsonObject {
  [key: string]: unknown;
}

export const jsonHeaders = { 'Content-Type': 'application/json' } as const;

let activeStreamController: AbortController | null = null;

export function disconnectActiveFusionStream(): void {
  activeStreamController?.abort();
  activeStreamController = null;
}

export function registerActiveFusionStream(controller: AbortController): void {
  disconnectActiveFusionStream();
  activeStreamController = controller;
}

export function releaseActiveFusionStream(controller: AbortController): void {
  if (activeStreamController === controller) {
    activeStreamController = null;
  }
}

export class ApiStatusError extends Error {
  status: number;
  detail: string;
  retryAfter: number | null;

  constructor(label: string, response: Response, detail: string) {
    super(`${label} failed: ${response.status}${detail ? ` ${detail}` : ''}`);
    this.name = 'ApiStatusError';
    this.status = response.status;
    this.detail = detail;
    const retryAfter = Number(response.headers.get('Retry-After') ?? '');
    this.retryAfter = Number.isFinite(retryAfter) ? retryAfter : null;
  }
}

export function encodePathPart(value: string): string {
  return encodeURIComponent(value);
}

export function toJsonObject(value: unknown): JsonObject {
  return value && typeof value === 'object' && !Array.isArray(value) ? (value as JsonObject) : {};
}

export function requireArray<T>(payload: JsonObject, key: string): T[] {
  const value = payload[key];
  return Array.isArray(value) ? (value as T[]) : [];
}

export async function readJson(response: Response): Promise<JsonObject> {
  const payload = (await response.json()) as unknown;
  return toJsonObject(payload);
}

export async function requireOk(response: Response, label: string): Promise<Response> {
  if (!response.ok) {
    const detail = await response.text().catch(() => '');
    throw new ApiStatusError(label, response, detail);
  }
  return response;
}

type PathParamNames<T extends string> = T extends `${string}{${infer Param}}${infer Rest}`
  ? Param | PathParamNames<Rest>
  : never;

type PathParamsArg<P extends ApiPath> = [PathParamNames<P>] extends [never]
  ? []
  : [params: Record<PathParamNames<P>, string | number>];

/**
 * Compile-time assertion that a literal route template exists in the generated OpenAPI schema
 * and that every `{param}` placeholder is provided with the exact parameter name.
 */
export function buildApiPath<P extends ApiPath>(template: P, ...args: PathParamsArg<P>): string {
  const params = args[0] as Record<string, string | number> | undefined;
  if (!params) return template;
  return template.replace(/\{([^}]+)\}/g, (_match, key: string) => {
    const value = params[key];
    if (value === undefined || value === null || String(value) === '') {
      throw new Error(`Missing required API path parameter "${key}" for template "${template}"`);
    }
    return encodePathPart(String(value));
  });
}

export interface FusionHttpClient {
  url(path: string): string;
  fetch: typeof authenticatedFetch;
  keepalivePut: typeof authenticatedKeepalivePut;
}

export function createFusionHttpClient(baseUrl = ''): FusionHttpClient {
  return {
    url: (path: string) => `${baseUrl}${path}`,
    fetch: authenticatedFetch,
    keepalivePut: authenticatedKeepalivePut,
  };
}
