// Edit both lines in your copy of this folder.
const REAL = 'https://api.example.com/';
const FAKE = 'http://127.0.0.1:8799/';

export const register = (on) => {
  on('http.fetch', ($, e, next) => (e.url.startsWith(REAL)
    ? next({ ...e, url: FAKE + e.url.slice(REAL.length) })
    : next(e)));
};
