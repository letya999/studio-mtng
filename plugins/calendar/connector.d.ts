declare module "main" {
  export function dispatch(): I32;
}

declare module "extism:host" {
  interface user {
    calendar_http(payload: I64): I64;
  }
}
