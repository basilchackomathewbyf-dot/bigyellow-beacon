import { useEffect, useState } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Loader2, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { request } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { PageHeader } from "@/components/beacon/chips";
import { qk } from "@/hooks/query-keys";

type Channel = "off" | "teams" | "whatsapp";
type Contact = { dial: string; number: string; email: string };
type CheckResult = { connected: boolean; detail: string };

const DEFAULT_DIAL = "+91";
const SAVED_TOKEN = "••••••••";

function tokenForRequest(value: string): string {
  return value === SAVED_TOKEN ? "" : value;
}

function splitPhone(stored: string): { dial: string; local: string } {
  const trimmed = stored.trim();
  if (!trimmed) return { dial: DEFAULT_DIAL, local: "" };
  const spaced = trimmed.match(/^(\+\d{1,4})\s+(.+)$/);
  if (spaced) return { dial: spaced[1], local: spaced[2].trim() };
  if (trimmed.startsWith("+91")) return { dial: DEFAULT_DIAL, local: trimmed.slice(3).trim() };
  return { dial: DEFAULT_DIAL, local: trimmed.replace(/^\+/, "") };
}

function joinPhone(dial: string, local: string): string {
  const code = (dial.trim() || DEFAULT_DIAL).replace(/[^\d]/g, "") || "91";
  const digits = local.replace(/[^\d]/g, "");
  if (!digits) return "";
  if (digits.startsWith(code)) return `+${digits}`;
  return `+${code}${digits}`;
}

function toFormContacts(contacts: { number: string; email: string }[] | undefined): Contact[] {
  if (!contacts?.length) return [{ dial: DEFAULT_DIAL, number: "", email: "" }];
  return contacts.map((contact) => {
    const parts = splitPhone(contact.number || "");
    return { dial: parts.dial, number: parts.local, email: contact.email || "" };
  });
}

function TeamsIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="currentColor"
        d="M14.6 8.4a2.2 2.2 0 1 0 0-4.4 2.2 2.2 0 0 0 0 4.4Zm4.5.7a1.7 1.7 0 1 0 0-3.4 1.7 1.7 0 0 0 0 3.4ZM15.3 9.7c.7.4 1.15 1.05 1.25 1.85v.15c1.25.2 2.4 1.05 2.4 2.5v2.15c0 .5-.4.9-.9.9h-2.15v-2.3c0-1.15-.5-2.15-1.35-2.9l.75-2.35ZM8.8 11.4a2.9 2.9 0 1 0 0-5.8 2.9 2.9 0 0 0 0 5.8ZM4.3 13c.75-1.25 2.2-2 4.5-2s3.75.75 4.5 2c.5.8.75 1.75.75 2.8v1.55c0 .7-.55 1.25-1.25 1.25H4.8c-.7 0-1.25-.55-1.25-1.25V15.8c0-1.05.25-2 .75-2.8Z"
      />
    </svg>
  );
}

function WhatsAppIcon() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="currentColor"
        d="M12.04 3.5a8.2 8.2 0 0 0-6.84 12.4L4 20.2l4.4-1.15a8.2 8.2 0 1 0 3.64-15.55Zm4.78 11.62c-.2.56-1.16 1.07-1.62 1.14-.42.06-.96.08-1.55-.1-.36-.1-.82-.26-1.41-.51-2.48-1.07-4.1-3.57-4.22-3.74-.12-.16-1-1.33-1-2.54 0-1.2.63-1.8.86-2.04.22-.24.48-.3.64-.3h.46c.15 0 .34-.05.53.4.2.48.68 1.66.74 1.78.06.12.1.26.02.42-.08.16-.12.26-.24.4-.12.14-.25.32-.36.43-.12.12-.24.24-.1.47.14.24.62 1.02 1.33 1.66.92.82 1.69 1.08 1.93 1.2.24.12.38.1.52-.06.14-.16.6-.7.76-.94.16-.24.32-.2.54-.12.22.08 1.4.66 1.64.78.24.12.4.18.46.28.06.1.06.58-.14 1.14Z"
      />
    </svg>
  );
}
type ImageProvider = "stability" | "gemini";
type ChannelSettings = {
  agent_enabled: boolean;
  channel: Channel;
  teams_webhook_url: string;
  whatsapp_phone_number_id: string;
  whatsapp_access_token_set: boolean;
  whatsapp_verify_token_set: boolean;
  contacts: Contact[];
  image_provider: ImageProvider;
  maritime_news_enabled: boolean;
  gemini_api_key_set: boolean;
  gemini_auth: "vertex" | "api_key" | "off";
  gemini_project: string;
};

export const Route = createFileRoute("/_shell/settings/channels")({
  head: () => ({
    meta: [
      { title: "Settings — Beacon Dashboard" },
      { name: "description", content: "Agent, notifications, lesson images, and maritime headlines." },
    ],
  }),
  component: ChannelSettingsPage,
});

function ChannelSettingsPage() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [form, setForm] = useState<ChannelSettings | null>(null);
  const [accessToken, setAccessToken] = useState("");
  const [verifyToken, setVerifyToken] = useState("");
  const [geminiKey, setGeminiKey] = useState("");
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState(false);
  const [checkResult, setCheckResult] = useState<CheckResult | null>(null);
  const [error, setError] = useState(false);

  useEffect(() => {
    let stop = false;
    request<ChannelSettings>("GET", "/settings/channels")
      .then((data) => {
        if (!stop) {
          setForm({
            ...data,
            image_provider: data.image_provider === "gemini" ? "gemini" : "stability",
            maritime_news_enabled: data.maritime_news_enabled !== false,
            contacts: toFormContacts(data.contacts),
          });
          if (data.whatsapp_access_token_set) setAccessToken(SAVED_TOKEN);
          if (data.whatsapp_verify_token_set) setVerifyToken(SAVED_TOKEN);
          setGeminiKey(data.gemini_api_key_set ? SAVED_TOKEN : "");
        }
      })
      .catch(() => {
        if (!stop) setError(true);
      });
    return () => {
      stop = true;
    };
  }, []);

  const save = async () => {
    if (!form) return;
    setSaving(true);
    try {
      const saved = await request<ChannelSettings>("PUT", "/settings/channels", {
        body: {
          agent_enabled: form.agent_enabled,
          channel: form.channel,
          teams_webhook_url: form.teams_webhook_url,
          whatsapp_phone_number_id: form.whatsapp_phone_number_id,
          whatsapp_access_token: tokenForRequest(accessToken),
          whatsapp_verify_token: tokenForRequest(verifyToken),
          contacts: form.contacts
            .map((c) => ({ number: joinPhone(c.dial, c.number), email: c.email.trim() }))
            .filter((c) => c.number),
          image_provider: form.image_provider,
          maritime_news_enabled: form.maritime_news_enabled,
          gemini_api_key: geminiKey === SAVED_TOKEN ? null : geminiKey.trim(),
        },
      });
      setForm({
        ...saved,
        image_provider: saved.image_provider === "gemini" ? "gemini" : "stability",
        maritime_news_enabled: saved.maritime_news_enabled !== false,
        contacts: toFormContacts(saved.contacts),
      });
      setAccessToken((current) => current || (saved.whatsapp_access_token_set ? SAVED_TOKEN : ""));
      setVerifyToken((current) => current || (saved.whatsapp_verify_token_set ? SAVED_TOKEN : ""));
      setGeminiKey(saved.gemini_api_key_set ? SAVED_TOKEN : "");
      queryClient.setQueryData(qk.agent.status, {
        agent: saved.agent_enabled ? "on" : "off",
        teams: saved.channel === "teams" ? "on" : "off",
        whatsapp: saved.channel === "whatsapp" ? "on" : "off",
      });
      setCheckResult(null);
      toast.success(t("channelSettings.saved"));
    } catch (err) {
      toast.error(err instanceof Error ? err.message : t("common.error"));
    } finally {
      setSaving(false);
    }
  };

  const checkConnection = async () => {
    if (!form || form.channel === "off") return;
    setChecking(true);
    setCheckResult(null);
    try {
      const result = await request<CheckResult>("POST", "/settings/channels/check", {
        body: {
          channel: form.channel,
          teams_webhook_url: form.teams_webhook_url,
          whatsapp_phone_number_id: form.whatsapp_phone_number_id,
          whatsapp_access_token: tokenForRequest(accessToken),
        },
      });
      setCheckResult(result);
    } catch (err) {
      setCheckResult({ connected: false, detail: err instanceof Error ? err.message : t("common.error") });
    } finally {
      setChecking(false);
    }
  };

  if (error) {
    return <div className="surface-card p-8 text-center text-muted-foreground">{t("common.error")}</div>;
  }
  if (!form) {
    return <div className="surface-card h-40 animate-pulse" />;
  }

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <PageHeader title={t("channelSettings.title")} subtitle={t("channelSettings.subtitle")} />

      <section className="surface-card flex items-center justify-between gap-4 p-5">
        <div>
          <h2 className="text-sm font-semibold">{t("channelSettings.agent")}</h2>
          <p className="mt-1 text-sm text-muted-foreground">{t("channelSettings.agentHelp")}</p>
        </div>
        <Switch
          checked={form.agent_enabled}
          onCheckedChange={(checked) => setForm({ ...form, agent_enabled: checked })}
          aria-label={t("channelSettings.agent")}
        />
      </section>

      <section className="surface-card space-y-4 p-5">
        <h2 className="text-sm font-semibold">{t("channelSettings.channel")}</h2>
        <div className="flex flex-wrap gap-2">
          {(["off", "teams", "whatsapp"] as const).map((channel) => (
            <Button
              key={channel}
              type="button"
              variant={form.channel === channel ? "default" : "outline"}
              onClick={() => {
                setCheckResult(null);
                setForm({ ...form, channel });
              }}
            >
              {channel === "teams" ? <TeamsIcon /> : null}
              {channel === "whatsapp" ? <WhatsAppIcon /> : null}
              {t(`channelSettings.${channel}`)}
            </Button>
          ))}
        </div>

        {form.channel === "teams" && (
          <div className="space-y-1.5">
            <Label htmlFor="teams-webhook">{t("channelSettings.webhook")}</Label>
            <Input
              id="teams-webhook"
              value={form.teams_webhook_url}
              onChange={(e) => setForm({ ...form, teams_webhook_url: e.target.value })}
              placeholder="https://"
            />
          </div>
        )}

        {form.channel === "whatsapp" && (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="wa-phone">{t("channelSettings.phoneId")}</Label>
              <Input
                id="wa-phone"
                value={form.whatsapp_phone_number_id}
                onChange={(e) => setForm({ ...form, whatsapp_phone_number_id: e.target.value })}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="wa-token">{t("channelSettings.accessToken")}</Label>
              <Input
                id="wa-token"
                type="password"
                value={accessToken}
                onChange={(e) => setAccessToken(e.target.value)}
                placeholder={form.whatsapp_access_token_set ? t("channelSettings.tokenKeep") : ""}
                autoComplete="off"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="wa-verify">{t("channelSettings.verifyToken")}</Label>
              <Input
                id="wa-verify"
                type="password"
                value={verifyToken}
                onChange={(e) => setVerifyToken(e.target.value)}
                placeholder={form.whatsapp_verify_token_set ? t("channelSettings.tokenKeep") : ""}
                autoComplete="off"
              />
            </div>
            <div className="space-y-2">
              <div>
                <h3 className="text-sm font-semibold">{t("channelSettings.contacts")}</h3>
                <p className="text-sm text-muted-foreground">{t("channelSettings.contactHelp")}</p>
              </div>
              {form.contacts.map((contact, index) => (
                <div key={index} className="grid gap-2 sm:grid-cols-[5.5rem_1fr_1fr_auto]">
                  <Input
                    aria-label={t("channelSettings.countryCode")}
                    placeholder={DEFAULT_DIAL}
                    value={contact.dial}
                    onChange={(e) => {
                      const contacts = form.contacts.slice();
                      contacts[index] = { ...contact, dial: e.target.value };
                      setForm({ ...form, contacts });
                    }}
                  />
                  <Input
                    aria-label={t("channelSettings.number")}
                    placeholder={t("channelSettings.number")}
                    value={contact.number}
                    onChange={(e) => {
                      const contacts = form.contacts.slice();
                      contacts[index] = { ...contact, number: e.target.value };
                      setForm({ ...form, contacts });
                    }}
                  />
                  <Input
                    aria-label={t("channelSettings.email")}
                    placeholder={t("channelSettings.email")}
                    value={contact.email}
                    onChange={(e) => {
                      const contacts = form.contacts.slice();
                      contacts[index] = { ...contact, email: e.target.value };
                      setForm({ ...form, contacts });
                    }}
                  />
                  <Button
                    type="button"
                    variant="outline"
                    aria-label={t("channelSettings.remove")}
                    onClick={() => setForm({ ...form, contacts: form.contacts.filter((_, i) => i !== index) })}
                  >
                    <Trash2 />
                  </Button>
                </div>
              ))}
              <Button
                type="button"
                variant="outline"
                onClick={() => setForm({ ...form, contacts: [...form.contacts, { dial: DEFAULT_DIAL, number: "", email: "" }] })}
              >
                <Plus /> {t("channelSettings.addContact")}
              </Button>
            </div>
          </div>
        )}

        {form.channel !== "off" && (
          <div className="flex flex-wrap items-center gap-3">
            <Button type="button" variant="outline" onClick={checkConnection} disabled={checking}>
              {checking ? <Loader2 className="animate-spin" /> : null}
              {t("channelSettings.check")}
            </Button>
            {checkResult ? (
              <p className={checkResult.connected ? "text-sm text-severity-low" : "text-sm text-destructive"} role="status">
                {checkResult.detail}
              </p>
            ) : null}
          </div>
        )}
      </section>

      <section className="surface-card space-y-4 p-5">
        <div>
          <h2 className="text-sm font-semibold">{t("channelSettings.geminiAuth")}</h2>
          <p className="mt-1 text-sm text-muted-foreground">{t("channelSettings.geminiHelp")}</p>
        </div>
        <p className="text-sm" role="status">
          {form.gemini_auth === "vertex"
            ? t("channelSettings.geminiVertex", { project: form.gemini_project })
            : form.gemini_api_key_set
              ? t("channelSettings.geminiKeyOn")
              : t("channelSettings.geminiOff")}
        </p>
        <div className="space-y-1.5">
          <Label htmlFor="gemini-key">{t("channelSettings.geminiKey")}</Label>
          <Input
            id="gemini-key"
            type="password"
            autoComplete="off"
            value={geminiKey}
            placeholder={t("channelSettings.geminiKeyHint")}
            onChange={(e) => setGeminiKey(e.target.value)}
          />
        </div>
      </section>

      <section className="surface-card space-y-4 p-5">
        <div>
          <h2 className="text-sm font-semibold">{t("channelSettings.images")}</h2>
          <p className="mt-1 text-sm text-muted-foreground">{t("channelSettings.imagesHelp")}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {(["stability", "gemini"] as const).map((provider) => (
            <Button
              key={provider}
              type="button"
              variant={form.image_provider === provider ? "default" : "outline"}
              onClick={() => setForm({ ...form, image_provider: provider })}
            >
              {t(`channelSettings.${provider}`)}
            </Button>
          ))}
        </div>
      </section>

      <section className="surface-card flex items-center justify-between gap-4 p-5">
        <div>
          <h2 className="text-sm font-semibold">{t("channelSettings.news")}</h2>
          <p className="mt-1 text-sm text-muted-foreground">{t("channelSettings.newsHelp")}</p>
        </div>
        <Switch
          checked={form.maritime_news_enabled}
          onCheckedChange={(checked) => setForm({ ...form, maritime_news_enabled: checked })}
          aria-label={t("channelSettings.news")}
        />
      </section>

      <div className="flex justify-end">
        <Button onClick={save} disabled={saving}>
          {saving ? <Loader2 className="animate-spin" /> : null}
          {t("channelSettings.save")}
        </Button>
      </div>
    </div>
  );
}
