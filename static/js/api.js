// Talks to the server. Failures become ApiErrors that carry the offending field.

class ApiError extends Error {
  constructor(message, status = 0, field = null) {
    super(message);
    this.status = status;
    this.field = field;
  }
}

async function request(method, path, body) {
  let response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError('The app does not answer. Is it still running?');
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(data?.error || `The app answered with an error (${response.status}).`, response.status, data?.field);
  return data;
}

export const api = {
  get: (path) => request('GET', path),
  post: (path, body = {}) => request('POST', path, body),
  put: (path, body) => request('PUT', path, body),
  patch: (path, body) => request('PATCH', path, body),
  remove: (path) => request('DELETE', path),
};
