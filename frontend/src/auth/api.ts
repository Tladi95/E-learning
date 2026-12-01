export type AuthUser = {
  id: number
  email: string
  name: string
  role: 'SUPER_ADMIN' | 'ADMIN' | 'STUDENT'
  status:
    | 'INVITED'
    | 'UNVERIFIED'
    | 'PENDING_APPROVAL'
    | 'ACTIVE'
    | 'REJECTED'
}

type ApiPayload = {
  detail?: string
  code?: string
  [key: string]: unknown
}

const apiBase = import.meta.env.VITE_API_BASE_URL ?? ''

export class ApiError extends Error {
  status: number
  code?: string

  constructor(message: string, status: number, code?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

function firstMessage(value: unknown): string | undefined {
  if (typeof value === 'string') return value
  if (Array.isArray(value)) {
    return value.find((item): item is string => typeof item === 'string')
  }
  if (value && typeof value === 'object') {
    for (const fieldMessages of Object.values(value)) {
      const message = firstMessage(fieldMessages)
      if (message) return message
    }
  }
  return undefined
}

async function parseResponse<T>(response: Response): Promise<T> {
  if (response.status === 204) return undefined as T
  let payload: ApiPayload
  try {
    payload = (await response.json()) as ApiPayload
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error
    throw new ApiError(
      response.ok
        ? 'The server returned an invalid response.'
        : 'The request could not be completed.',
      response.status,
    )
  }
  if (!response.ok) {
    throw new ApiError(
      firstMessage(payload.detail) ??
        firstMessage(payload) ??
        'The request could not be completed.',
      response.status,
      payload.code,
    )
  }
  return payload as T
}

export async function fetchCsrfToken(): Promise<string> {
  const response = await fetch(`${apiBase}/api/auth/csrf/`, {
    credentials: 'include',
    headers: { Accept: 'application/json' },
  })
  const payload = await parseResponse<{ csrfToken: string }>(response)
  return payload.csrfToken
}

async function requestApi<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const method = (options.method ?? 'GET').toUpperCase()
  const headers = new Headers(options.headers)
  headers.set('Accept', 'application/json')
  if (options.body) headers.set('Content-Type', 'application/json')
  if (!['GET', 'HEAD', 'OPTIONS', 'TRACE'].includes(method)) {
    headers.set('X-CSRFToken', await fetchCsrfToken())
  }

  const response = await fetch(`${apiBase}/api/${path}`, {
    ...options,
    method,
    headers,
    credentials: 'include',
  })
  return parseResponse<T>(response)
}

export function apiRequest<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  return requestApi(`auth/${path}`, options)
}

export function resourceRequest<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  return requestApi(path, options)
}

export function post<T>(
  path: string,
  body?: Record<string, string>,
): Promise<T> {
  return apiRequest<T>(path, {
    method: 'POST',
    body: JSON.stringify(body ?? {}),
  })
}

export function resourcePost<T>(
  path: string,
  body?: Record<string, string>,
): Promise<T> {
  return resourceRequest(path, {
    method: 'POST',
    body: JSON.stringify(body ?? {}),
  })
}
