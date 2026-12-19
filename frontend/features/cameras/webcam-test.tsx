"use client";

import { useEffect, useRef, useState } from "react";
import { FlaskConical, Video, VideoOff } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { SimpleSelect } from "@/components/common/form-controls";
import { Section } from "@/components/common/page-header";
import { errorMessage } from "@/lib/api/client";
import { engineJson } from "@/lib/api/engine";
import { useAllCameras } from "@/lib/api/queries";
import { useAuth } from "@/lib/auth/auth-provider";
import { P } from "@/lib/auth/permissions";

/**
 * Development tools. The browser preview only checks that a webcam works on this computer; frames are
 * never uploaded or recorded. Real detection runs on the AI engine against cameras configured in the system.
 */
export function WebcamTest() {
  const { can } = useAuth();
  const video = useRef<HTMLVideoElement>(null);
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [error, setError] = useState<string | null>(null);
  const cameras = useAllCameras();
  const [cameraId, setCameraId] = useState("");
  const [sending, setSending] = useState(false);

  useEffect(() => {
    if (video.current) video.current.srcObject = stream;
    return () => stream?.getTracks().forEach((t) => t.stop());
  }, [stream]);

  const start = async () => {
    setError(null);
    try {
      setStream(await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 }, audio: false }));
    } catch (e) {
      setError((e as Error).name === "NotAllowedError" ? "Camera permission was denied." : "No webcam is available on this computer.");
    }
  };
  const stop = () => setStream(null);

  const sendTest = async () => {
    setSending(true);
    try {
      await engineJson(`cameras/${cameraId}/test-event`, { method: "POST", body: JSON.stringify({ event_type: "PERSON_DETECTED" }) });
      toast.success("Test event queued on the AI engine. It appears in the feed marked as Test.");
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setSending(false);
    }
  };

  const testCameras = (cameras.data ?? []).filter((c) => c.is_enabled);

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Section title="Browser webcam check" description="Local preview only. Frames are not sent anywhere and nothing is recorded.">
        <div className="space-y-3 p-3">
          <div className="relative aspect-video overflow-hidden rounded-sm bg-neutral-900">
            <video ref={video} autoPlay muted playsInline className={stream ? "size-full object-contain" : "hidden"} />
            {!stream && (
              <div className="flex size-full flex-col items-center justify-center gap-2 text-neutral-400">
                <VideoOff className="size-6" />
                <p className="text-xs">{error ?? "Webcam preview is off"}</p>
              </div>
            )}
          </div>
          <div className="flex gap-2">
            {stream ? (
              <Button variant="outline" size="sm" onClick={stop}>
                <VideoOff /> Stop preview
              </Button>
            ) : (
              <Button variant="outline" size="sm" onClick={start}>
                <Video /> Start preview
              </Button>
            )}
          </div>
        </div>
      </Section>
      <Section title="AI engine webcam test" description="Detection runs on the AI engine, not in the browser">
        <div className="space-y-4 p-4 text-sm">
          <ol className="list-decimal space-y-2 pl-4 text-muted-foreground">
            <li>
              Add a camera of type <span className="text-foreground">Webcam</span> with device index{" "}
              <span className="text-foreground">0</span> and mark it as a test device.
            </li>
            <li>
              The AI engine picks it up automatically, or run the standalone test window on the engine machine:
              <code className="mt-1 block rounded-sm bg-muted px-2 py-1 text-xs text-foreground">
                python -m app.tools.webcam_test --device 0 --camera-id &lt;camera id&gt; --send
              </code>
            </li>
            <li>Select the camera in the Cameras tab above to see the annotated stream and its detections.</li>
          </ol>
          {can(P.CAMERAS_WRITE) && (
            <div className="space-y-2 rounded-md border p-3">
              <p className="flex items-center gap-2 font-medium">
                <FlaskConical className="size-4" /> Send a test event
              </p>
              <p className="text-xs text-muted-foreground">
                Creates a PERSON_DETECTED event marked <span className="text-foreground">test</span> and pending review, to verify
                the engine → backend → dashboard path. Test events are labelled in every feed.
              </p>
              <div className="flex flex-wrap gap-2">
                <SimpleSelect
                  className="w-64"
                  value={cameraId}
                  onChange={setCameraId}
                  placeholder="Choose camera"
                  options={testCameras.map((c) => ({ value: c.id, label: c.name }))}
                />
                <Button size="sm" onClick={sendTest} disabled={!cameraId || sending}>
                  Send test event
                </Button>
              </div>
            </div>
          )}
        </div>
      </Section>
    </div>
  );
}
