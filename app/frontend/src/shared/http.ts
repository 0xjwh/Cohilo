export type JsonResponse<
  Operation extends { responses: { 200: { content: { 'application/json': unknown } } } },
> = Operation['responses'][200]['content']['application/json'];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    cache: 'no-store',
    ...options,
    headers: {
      Accept: 'application/json',
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...options.headers,
    },
  });
  const data = await response.json();
  if (!response.ok) {
    const detail = data?.error ?? data?.detail;
    throw new ApiError(
      response.status,
      typeof detail === 'string' ? detail : 'Request failed (' + response.status + ').',
    );
  }
  return data as T;
}
export const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : 'The request could not be completed.';
