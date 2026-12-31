"use client";

/* eslint-disable @next/next/no-img-element -- preview mirrors remote card media */
import { CSSProperties, useState } from "react";
import { CardMedia, categoryLabel, ImageMeta, languageLabel, Option, optionImageMeta, previewImageFit } from "@/lib/cms";

/** Equal columns that long words cannot widen. */
const TILE_GRID: CSSProperties = { display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 8 };
/** One fixed frame for every image in a grid, independent of the label below it. */
const TILE_FRAME: CSSProperties = {
  display: "block",
  width: "100%",
  height: "auto",
  aspectRatio: "1 / 1",
  flexShrink: 0,
  borderRadius: 8,
  background: "#150E2B",
};
const WRAP: CSSProperties = { minWidth: 0, overflowWrap: "anywhere" };

function MediaLink({ href, label }: { href?: string; label: string }) {
  if (!href?.startsWith("https://")) return null;
  return (
    <>
      {" · "}
      <a href={href} target="_blank" rel="noreferrer" className="underline">
        {label}
      </a>
    </>
  );
}

function MediaCredit({ meta }: { meta: ImageMeta }) {
  const line = [meta.subject, meta.relation, meta.credit, meta.license].filter(Boolean).join(" · ");
  return (
    <p className="mb-2 text-[11px] text-lilac" style={WRAP}>
      {line}
      <MediaLink href={meta.sourceUrl} label="source" />
      <MediaLink href={meta.licenseUrl} label="licence" />
    </p>
  );
}

/**
 * Preview shaped like the mobile feed card in apps/mobile/src/screens/feed/MomentFeedPage.tsx:
 * category header, prompt up to 24px, option rows with 16px labels, and quiz answers marked.
 */
export function ContentPreview({
  prompt,
  options,
  category,
  language,
  format,
  imageUrl,
  media,
  videoUrl,
  isQuiz,
  attributes,
}: {
  prompt: string | null | undefined;
  options: Option[];
  category?: string | null;
  language?: string | null;
  format?: string | null;
  imageUrl?: string | null;
  media?: CardMedia | null;
  videoUrl?: string | null;
  isQuiz?: boolean;
  attributes?: Record<string, unknown> | null;
}) {
  const [reveal, setReveal] = useState(false);
  const imageOptions = options.some((option) => Boolean(option.imageUrl));
  const quiz = isQuiz ?? options.some((option) => option.isCorrect);
  const hindi = language === "hi";

  if (!options.length && attributes && Object.keys(attributes).length) {
    return <GameItemPreview attributes={attributes} format={format} category={category} language={language} prompt={prompt} />;
  }

  return (
    <div className="mx-auto w-full max-w-[360px]">
      <div
        className="rounded-[28px] p-3"
        style={{ background: "linear-gradient(180deg, rgba(255,77,141,0.10), rgba(29,16,19,0.92)), #1d1013" }}
      >
        <div
          className="overflow-hidden border"
          style={{
            background: "#211540",
            borderRadius: 28,
            borderColor: "rgba(42, 27, 78, 0.9)",
            padding: "14px 16px 10px",
          }}
        >
          <div className="mb-2 flex items-center justify-between text-[11px] text-lilac">
            <span>{categoryLabel(category)}</span>
            <span>
              {languageLabel(language)} · {format || (quiz ? "quiz" : "poll")}
            </span>
          </div>
          {imageUrl && !videoUrl ? (
            <img src={imageUrl} alt={media?.prompt?.alt ?? ""} className="mx-auto mb-3 max-h-44 rounded-2xl object-contain" />
          ) : null}
          {imageUrl && media?.prompt ? <MediaCredit meta={media.prompt} /> : null}
          {!imageUrl && !imageOptions && media?.status === "fallback" ? (
            <p className="mb-2 text-[11px] text-lilac">No image, showing fallback{media.reason ? ` (${media.reason})` : ""}</p>
          ) : null}
          <p
            lang={hindi ? "hi" : "en"}
            className="font-display text-paper"
            style={{ fontSize: 24, lineHeight: "31px", fontWeight: 700 }}
          >
            {prompt || " "}
          </p>
          {videoUrl ? (
            <video src={videoUrl} controls className="mt-3 w-full rounded-2xl" preload="metadata" />
          ) : null}
          <p className="mt-2 text-lilac" style={{ fontSize: 14, lineHeight: "20px" }}>
            {quiz ? "Pick the correct answer" : "Pick your answer"}
          </p>
          {imageOptions ? (
            <>
              <div className="mt-3" style={TILE_GRID} data-preview="image-grid">
                {options.map((option, index) => {
                  const correct = reveal && quiz && option.isCorrect;
                  const meta = optionImageMeta(media, option, index);
                  return (
                    <div
                      key={option.id ?? index}
                      data-preview="image-tile"
                      style={{
                        display: "flex",
                        flexDirection: "column",
                        gap: 8,
                        minWidth: 0,
                        borderRadius: 14,
                        padding: 8,
                        background: correct ? "rgba(198,255,61,0.12)" : "#2a1b4e",
                        // Constant width, so revealing the answer does not resize one image.
                        border: `1.5px solid ${correct ? "#c6ff3d" : "rgba(245, 240, 255, 0.14)"}`,
                      }}
                    >
                      {option.imageUrl ? (
                        <img
                          src={option.imageUrl}
                          alt={meta?.alt ?? ""}
                          data-preview="tile-image"
                          style={{ ...TILE_FRAME, objectFit: previewImageFit(meta) }}
                        />
                      ) : (
                        <div data-preview="tile-image" aria-hidden style={TILE_FRAME} />
                      )}
                      <span
                        lang={hindi ? "hi" : "en"}
                        style={{ ...WRAP, fontSize: 16, lineHeight: "22px", fontWeight: 600, textAlign: "center" }}
                      >
                        {option.label || (option.imageUrl ? "" : "—")}
                        {correct ? <span className="text-lime"> ✓</span> : null}
                      </span>
                    </div>
                  );
                })}
              </div>
              <div className="mt-2">
                {options.map((option, index) => {
                  const meta = optionImageMeta(media, option, index);
                  return meta ? <MediaCredit key={option.id ?? index} meta={meta} /> : null;
                })}
              </div>
            </>
          ) : (
            <div className="mt-3 flex flex-col gap-2.5">
              {options.map((option, index) => {
                const correct = reveal && quiz && option.isCorrect;
                return (
                  <div
                    key={option.id ?? index}
                    className="flex items-center gap-3 border"
                    style={{
                      minHeight: 56,
                      borderRadius: 16,
                      padding: "14px 16px",
                      background: correct ? "rgba(198,255,61,0.12)" : "#2a1b4e",
                      borderColor: correct ? "#c6ff3d" : "rgba(245, 240, 255, 0.14)",
                      borderWidth: correct ? 2 : 1,
                    }}
                  >
                    <span
                      lang={hindi ? "hi" : "en"}
                      className="flex-1"
                      style={{ ...WRAP, fontSize: options.length > 4 ? 15 : 16, lineHeight: "22px", fontWeight: 600 }}
                    >
                      {option.label || "—"}
                    </span>
                    {correct ? <span className="text-lime">✓</span> : null}
                  </div>
                );
              })}
            </div>
          )}
        </div>
        <div className="mt-2 flex items-center gap-2 px-2 pb-1">
          <span
            className="flex h-8 w-8 items-center justify-center rounded-full"
            style={{ background: quiz ? "rgba(198,255,61,0.15)" : "rgba(255,77,141,0.15)", color: quiz ? "#c6ff3d" : "#FF4D8D" }}
          >
            {quiz ? "?" : "▮"}
          </span>
          <div>
            <p className="text-sm font-semibold">{categoryLabel(category)}</p>
            <p className="text-xs text-lilac">{quiz ? (format === "quiz" ? "Quiz" : "Trivia") : "Poll"}</p>
          </div>
        </div>
      </div>
      {quiz ? (
        <button
          type="button"
          onClick={() => setReveal((value) => !value)}
          className="mx-auto mt-2 block text-xs text-lilac underline"
        >
          {reveal ? "Hide correct answer" : "Reveal correct answer"}
        </button>
      ) : null}
    </div>
  );
}

function GameItemPreview({
  attributes,
  format,
  category,
  language,
  prompt,
}: {
  attributes: Record<string, unknown>;
  format?: string | null;
  category?: string | null;
  language?: string | null;
  prompt?: string | null;
}) {
  const pairs = Array.isArray(attributes.pairs) ? (attributes.pairs as unknown[]) : [];
  const left = attributes.a as { label?: string } | undefined;
  const right = attributes.b as { label?: string } | undefined;
  const distractors = Array.isArray(attributes.distractors) ? (attributes.distractors as string[]) : [];
  const choices = [left?.label, right?.label, ...distractors].filter((value): value is string => Boolean(value));
  const media = [attributes.leftImage, attributes.rightImage, attributes.image, attributes.imageUrl].filter(
    (value): value is string => typeof value === "string" && /^https?:/.test(value),
  );
  return (
    <div className="mx-auto w-full max-w-[360px] rounded-[28px] border border-line bg-[#211540] p-4">
      <div className="mb-2 flex items-center justify-between text-[11px] text-lilac">
        <span>{categoryLabel(category)}</span>
        <span>
          {languageLabel(language)} · {format || "game"}
        </span>
      </div>
      <p className="font-display" style={{ fontSize: 22, lineHeight: "28px", fontWeight: 700 }}>
        {prompt}
      </p>
      {media.length ? (
        <div className="mt-3" style={TILE_GRID} data-preview="image-grid">
          {media.map((src, index) => (
            <img key={`${index}-${src}`} src={src} alt="" data-preview="tile-image" style={{ ...TILE_FRAME, objectFit: "contain" }} />
          ))}
        </div>
      ) : null}
      {choices.length ? (
        <div className="mt-3 flex flex-col gap-2.5">
          {choices.map((choice) => (
            <div key={choice} className="rounded-2xl border border-line bg-card-alt px-4 py-3 text-base font-semibold">
              {choice}
            </div>
          ))}
        </div>
      ) : null}
      {pairs.length ? (
        <div className="mt-3 grid grid-cols-3 gap-2">
          {pairs.slice(0, 12).map((pair, index) => (
            <div key={index} className="rounded-xl bg-card-alt p-2 text-center text-xs">
              {typeof pair === "object" && pair ? JSON.stringify(pair).slice(0, 40) : String(pair)}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}
