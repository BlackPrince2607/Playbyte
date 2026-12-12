import { api, type CommentsPage, type MomentComment } from "../api";

export const COMMENT_MAX = 280;

export function setLike(momentId: string, liked: boolean) {
  return api<{ liked: boolean; likes: number }>(`/v1/moments/${momentId}/like`, { method: liked ? "PUT" : "DELETE" });
}

export function setGameLike(gameKey: string, liked: boolean) {
  return api<{ liked: boolean; likes: number }>(`/v1/games/${encodeURIComponent(gameKey)}/like`, {
    method: liked ? "PUT" : "DELETE",
  });
}

export function recordShare(momentId: string, channel = "system") {
  return api<{ created: boolean; shares: number }>(`/v1/moments/${momentId}/shares`, {
    method: "POST",
    body: JSON.stringify({ channel }),
  });
}

export function recordGameShare(gameKey: string, channel = "system") {
  return api<{ created: boolean; shares: number }>(`/v1/games/${encodeURIComponent(gameKey)}/shares`, {
    method: "POST",
    body: JSON.stringify({ channel }),
  });
}

function commentsPath(thread: { momentId?: string; gameKey?: string }, suffix = "") {
  if (thread.gameKey) return `/v1/games/${encodeURIComponent(thread.gameKey)}/comments${suffix}`;
  return `/v1/moments/${thread.momentId}/comments${suffix}`;
}

export function fetchComments(momentId: string, cursor?: string | null, gameKey?: string) {
  const qs = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return api<CommentsPage>(`${commentsPath({ momentId, gameKey })}${qs}`);
}

export function postComment(momentId: string, body: string, gameKey?: string) {
  return api<{ comment: MomentComment; total: number }>(commentsPath({ momentId, gameKey }), {
    method: "POST",
    body: JSON.stringify({ body }),
  });
}

export function deleteComment(momentId: string, commentId: string, gameKey?: string) {
  return api<{ deleted: boolean; total: number }>(commentsPath({ momentId, gameKey }, `/${commentId}`), {
    method: "DELETE",
  });
}

export function reportComment(commentId: string) {
  return api<{ id: string }>(`/v1/reports`, {
    method: "POST",
    body: JSON.stringify({ targetType: "comment", targetId: commentId }),
  });
}