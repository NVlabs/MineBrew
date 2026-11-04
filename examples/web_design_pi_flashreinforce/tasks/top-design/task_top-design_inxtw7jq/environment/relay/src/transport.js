import success from '../fixtures/success.json';
import empty from '../fixtures/empty.json';
import error from '../fixtures/error.json';
export async function requestInvite(email) {
  const mode = new URLSearchParams(location.search).get('signup') || 'success';
  if (mode === 'pending') return new Promise(() => {});
  await new Promise(resolve => setTimeout(resolve, 950));
  const response = ({success, empty, error})[mode] || success;
  if (response.status >= 400) throw Object.assign(new Error(response.body.message), response.body);
  return response.body;
}
