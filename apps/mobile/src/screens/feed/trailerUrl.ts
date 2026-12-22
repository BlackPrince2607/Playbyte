const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;
const YOUTUBE_HOSTS = new Set(["youtube.com", "www.youtube.com", "m.youtube.com"]);

export function youtubeId(input: string | null | undefined): string | null {
  if (!input) return null;
  try {
    const url = new URL(input);
    if ((url.protocol !== "https:" && url.protocol !== "http:") || url.username || url.password) return null;
    let id: string | null = null;
    const [, route, pathId, ...rest] = url.pathname.split("/");
    if (url.hostname === "youtu.be" && pathId === undefined) id = route;
    else if (YOUTUBE_HOSTS.has(url.hostname)) {
      if (url.pathname === "/watch") id = url.searchParams.get("v");
      else if (route === "embed" && !rest.length) id = pathId;
    }
    return id && VIDEO_ID.test(id) ? id : null;
  } catch {
    return null;
  }
}
