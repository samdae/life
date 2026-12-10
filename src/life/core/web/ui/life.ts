/* The shell (app.js) and the parts library (life-ui.js), for the React pages. Both are loaded before
   the React bundle; these are thin typed doors to them. */

export interface ApiError extends Error {
  status?: number;
  data?: any;
}

declare global {
  interface Window {
    Life: any;
    LifeUI: any;
  }
}

export const api = (method: string, url: string, body?: any): Promise<any> => window.Life.api(method, url, body);
/* run an action (life.core.actions): POST /api/actions/{key} */
export const act = (key: string, args?: any, typed?: any): Promise<any> => window.Life.act(key, args, typed);
/* this page again with what the server has now; resolves true when something changed */
export const refresh = (): Promise<boolean> => window.Life.refresh();
export const go = (url: string, options?: { replace?: boolean }): Promise<boolean> => window.Life.go(url, options);
export const toast = (message: string, opts?: any) => window.Life.toast(message, opts);
export const confirm = (message: string, opts?: any): Promise<boolean> => window.Life.confirm(message, opts);
export const ui = (): any => window.LifeUI;
/* this device's web push (app.js Life.push): supported(), current(), subscribe(), unsubscribe() */
export const push = (): any => window.Life.push;
