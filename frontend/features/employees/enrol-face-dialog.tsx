"use client";

import { useEffect, useRef, useState } from "react";
import { Camera, ImagePlus, ScanFace, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { engineJson } from "@/lib/api/engine";
import { errorMessage } from "@/lib/api/client";

const MIN_PHOTOS = 3;
const MAX_PHOTOS = 20;
const MAX_SIDE = 1280;
const GUIDE = ["Look straight at the camera", "Turn slightly to the left", "Turn slightly to the right", "Tilt your head slightly up", "Tilt your head slightly down"];

type Photo = { id: string; blob: Blob; url: string };
type EnrolResult = { success: boolean; sample_count: number; quality_score: number | null; failure_reason: string | null; rejected_samples: string[] };

/** Resizes to at most MAX_SIDE and re-encodes as JPEG, so uploads stay small and always readable. */
async function toJpeg(source: ImageBitmap | HTMLVideoElement): Promise<Blob> {
  const w = source instanceof HTMLVideoElement ? source.videoWidth : source.width;
  const h = source instanceof HTMLVideoElement ? source.videoHeight : source.height;
  const scale = Math.min(1, MAX_SIDE / Math.max(w, h));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(w * scale);
  canvas.height = Math.round(h * scale);
  canvas.getContext("2d")!.drawImage(source, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) => canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("Could not read the image"))), "image/jpeg", 0.92));
}

/**
 * Face enrolment from the browser. Photos come from the webcam or from files, are resized here and sent through the
 * authenticated proxy to the AI engine, which builds the encrypted template in memory. Nothing is stored by the browser
 * or the proxy; the preview thumbnails are released when the dialog closes.
 */
export function EnrolFaceDialog({ profileId, onDone }: { profileId: string; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState("webcam");
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<EnrolResult | null>(null);
  const [camError, setCamError] = useState<string | null>(null);
  const [camReady, setCamReady] = useState(false);
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const files = useRef<HTMLInputElement>(null);

  // The camera runs only while the dialog is open on the webcam tab; the cleanup always releases it.
  useEffect(() => {
    if (!open || tab !== "webcam") return;
    let cancelled = false;
    const media = navigator.mediaDevices?.getUserMedia
      ? navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: "user" }, audio: false })
      : Promise.reject(new Error("unsupported"));
    media
      .then((s) => {
        if (cancelled) return s.getTracks().forEach((t) => t.stop());
        stream.current = s;
        if (video.current) {
          video.current.srcObject = s;
          void video.current.play();
        }
        setCamError(null);
        setCamReady(true);
      })
      .catch(() => {
        if (!cancelled) setCamError("The webcam is unavailable: access was blocked, no camera was found, or the page is not on https:// or localhost. Upload photos instead.");
      });
    return () => {
      cancelled = true;
      stream.current?.getTracks().forEach((t) => t.stop());
      stream.current = null;
      setCamReady(false);
    };
  }, [open, tab]);

  function addPhoto(blob: Blob) {
    setResult(null);
    setPhotos((p) => (p.length >= MAX_PHOTOS ? p : [...p, { id: crypto.randomUUID(), blob, url: URL.createObjectURL(blob) }]));
  }
  function removePhoto(id: string) {
    setPhotos((p) => {
      const gone = p.find((x) => x.id === id);
      if (gone) URL.revokeObjectURL(gone.url);
      return p.filter((x) => x.id !== id);
    });
  }
  function clearPhotos() {
    setPhotos((p) => {
      p.forEach((x) => URL.revokeObjectURL(x.url));
      return [];
    });
    setResult(null);
  }

  async function capture() {
    if (!video.current || !camReady) return;
    try {
      addPhoto(await toJpeg(video.current));
    } catch (e) {
      toast.error(errorMessage(e));
    }
  }

  async function onFiles(list: FileList | null) {
    if (!list) return;
    for (const file of Array.from(list)) {
      if (!/^image\/(jpeg|png)$/.test(file.type)) {
        toast.error(`${file.name}: only JPEG or PNG photos are accepted`);
        continue;
      }
      try {
        addPhoto(await toJpeg(await createImageBitmap(file)));
      } catch {
        toast.error(`${file.name} could not be read as an image`);
      }
    }
    if (files.current) files.current.value = "";
  }

  async function submit() {
    setBusy(true);
    setResult(null);
    try {
      const form = new FormData();
      photos.forEach((p, i) => form.append("files", p.blob, `sample-${i + 1}.jpg`));
      const r = await engineJson<EnrolResult>(`enrollments/${profileId}`, { method: "POST", body: form });
      setResult(r);
      if (r.success) {
        toast.success("Face enrolled. Recognition is active for this employee.");
        onDone();
        handleOpen(false);
      }
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  function handleOpen(next: boolean) {
    setOpen(next);
    if (!next) {
      clearPhotos();
      setTab("webcam");
    }
  }

  const enough = photos.length >= MIN_PHOTOS;
  const prompt = GUIDE[photos.length % GUIDE.length];

  return (
    <Dialog open={open} onOpenChange={handleOpen}>
      <DialogTrigger asChild>
        <Button size="sm">
          <ScanFace /> Enrol face
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Enrol face</DialogTitle>
          <DialogDescription>
            Add {MIN_PHOTOS}–{MAX_PHOTOS} clear photos of this employee, one face per photo. Photos are processed in memory by the AI engine and are
            not saved; only an encrypted face template is kept.
          </DialogDescription>
        </DialogHeader>

        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            <TabsTrigger value="webcam">
              <Camera /> Use webcam
            </TabsTrigger>
            <TabsTrigger value="upload">
              <ImagePlus /> Upload photos
            </TabsTrigger>
          </TabsList>

          <TabsContent value="webcam" className="space-y-2">
            {camError ? (
              <p className="rounded-md border p-3 text-sm text-muted-foreground">{camError}</p>
            ) : (
              <>
                <div className="relative overflow-hidden rounded-md border bg-muted">
                  <video ref={video} muted playsInline className="aspect-video w-full -scale-x-100 object-cover" />
                  {camReady && (
                    <p className="absolute inset-x-0 bottom-0 bg-background/80 px-3 py-1.5 text-center text-sm font-medium">{prompt}</p>
                  )}
                </div>
                <Button onClick={capture} disabled={!camReady || photos.length >= MAX_PHOTOS} className="w-full">
                  <Camera /> Take photo ({photos.length}/{MAX_PHOTOS})
                </Button>
              </>
            )}
          </TabsContent>

          <TabsContent value="upload" className="space-y-2">
            <input ref={files} type="file" accept="image/jpeg,image/png" multiple hidden onChange={(e) => void onFiles(e.target.files)} />
            <button
              type="button"
              onClick={() => files.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                void onFiles(e.dataTransfer.files);
              }}
              className="flex w-full flex-col items-center gap-1 rounded-md border border-dashed p-6 text-sm text-muted-foreground hover:bg-muted"
            >
              <ImagePlus className="size-5" />
              Drop JPEG or PNG photos here, or click to choose
            </button>
          </TabsContent>
        </Tabs>

        {photos.length > 0 && (
          <ul className="grid grid-cols-5 gap-2">
            {photos.map((p, i) => (
              <li key={p.id} className="relative">
                {/* eslint-disable-next-line @next/next/no-img-element -- local blob preview */}
                <img src={p.url} alt={`Sample ${i + 1}`} className="aspect-square w-full rounded-md border object-cover" />
                <button
                  type="button"
                  onClick={() => removePhoto(p.id)}
                  aria-label={`Remove sample ${i + 1}`}
                  className="absolute -top-1.5 -right-1.5 rounded-full border bg-background p-0.5"
                >
                  <X className="size-3" />
                </button>
              </li>
            ))}
          </ul>
        )}

        <p className="text-xs text-muted-foreground">
          Tips: face the light, keep the face sharp and unobstructed (no mask or sunglasses), vary the angle slightly, and use the same kind of
          lighting as the camera that will recognise this person.
        </p>

        {result && !result.success && (
          <div className="space-y-1 rounded-md border border-destructive/40 p-3 text-sm" role="alert">
            <p className="font-medium">Enrolment failed{result.failure_reason ? `: ${result.failure_reason}` : ""}</p>
            {result.rejected_samples.length > 0 && (
              <ul className="list-disc pl-5 text-xs text-muted-foreground">
                {result.rejected_samples.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
            )}
            <p className="text-xs text-muted-foreground">Remove the rejected photos, add better ones and try again.</p>
          </div>
        )}

        <DialogFooter className="items-center">
          {photos.length > 0 && (
            <Button variant="ghost" onClick={clearPhotos} disabled={busy}>
              Clear
            </Button>
          )}
          <span className="text-xs text-muted-foreground sm:mr-auto">
            {photos.length}/{MIN_PHOTOS} minimum
          </span>
          <Button onClick={submit} disabled={!enough || busy}>
            {busy ? "Enrolling…" : "Enrol face"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
