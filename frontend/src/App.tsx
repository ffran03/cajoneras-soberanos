import { useCallback, useEffect, useMemo, useState } from "react";
import { Controls } from "./components/Controls";
import { CurveSection } from "./components/CurveSection";
import { DetailDrawer } from "./components/DetailDrawer";
import { EMPTY_FILTERS, Filters, type FilterState } from "./components/Filters";
import { Disclaimer, Header } from "./components/Header";
import { InstrumentTable } from "./components/InstrumentTable";
import { LadderGrid } from "./components/LadderGrid";
import { useLocalStorage, useTheme } from "./hooks/useLocalStorage";
import { useSnapshot } from "./hooks/useSnapshot";
import { fetchConfig, requestRefresh } from "./lib/api";
import * as f from "./lib/format";
import type { AppConfig, Family, Params } from "./lib/types";

const FALLBACK_DEFAULTS: Params = {
  target_nominal: 1_000_000,
  adj_pct: 0,
  adj_side: "mid",
  cer_infl: 2,
  dl_dev: 1.5,
  tc: null,
};

const FALLBACK_DISCLAIMER =
  "Los datos pueden tener demora. Los cálculos son orientativos y no constituyen asesoramiento financiero ni una recomendación de inversión.";

type Tab = "curvas" | "tabla" | "cajoneras";
const TABS: { key: Tab; label: string }[] = [
  { key: "curvas", label: "Curvas" },
  { key: "tabla", label: "Tabla" },
  { key: "cajoneras", label: "Cajoneras" },
];
const FAMILIES: Family[] = ["FIXED", "CER", "DL"];

function tabFromHash(): Tab | null {
  const h = window.location.hash.replace("#", "");
  return TABS.some((t) => t.key === h) ? (h as Tab) : null;
}

export default function App() {
  const [theme, setTheme] = useTheme();
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [params, setParams] = useLocalStorage<Params>("cajoneras.params", FALLBACK_DEFAULTS);
  const [intervalSec, setIntervalSec] = useLocalStorage<number>("cajoneras.refresh", 10);
  const [filters, setFilters] = useLocalStorage<FilterState>("cajoneras.filters", EMPTY_FILTERS);
  const [tab, setTab] = useLocalStorage<Tab>("cajoneras.tab", () => tabFromHash() ?? "curvas");
  const [selected, setSelected] = useState<string | null>(
    () => new URLSearchParams(window.location.search).get("bono")?.toUpperCase() ?? null,
  );

  // Enlaces directos: #curvas, #tabla, #cajoneras y ?bono=TICKER abren esa vista o ese bono.
  useEffect(() => {
    const h = tabFromHash();
    if (h) setTab(h);
    const onHash = () => {
      const t = tabFromHash();
      if (t) setTab(t);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [setTab]);

  useEffect(() => {
    const url = new URL(window.location.href);
    if (selected) url.searchParams.set("bono", selected);
    else url.searchParams.delete("bono");
    url.hash = tab;
    window.history.replaceState(null, "", url);
  }, [tab, selected]);

  useEffect(() => {
    const ctrl = new AbortController();
    fetchConfig(ctrl.signal)
      .then((c) => {
        setConfig(c);
        if (!window.localStorage.getItem("cajoneras.refresh")) setIntervalSec(c.refresh_seconds);
      })
      .catch(() => undefined);
    return () => ctrl.abort();
  }, [setIntervalSec]);

  const defaults: Params = useMemo(
    () => (config ? { ...config.defaults, tc: null } : FALLBACK_DEFAULTS),
    [config],
  );

  const snap = useSnapshot(params, intervalSec * 1000);
  const data = snap.data;
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState<string | null>(null);
  const refreshNow = useCallback(async () => {
    setRefreshing(true);
    const r = await requestRefresh();
    setRefreshError(r.ok ? null : r.error ?? "La fuente no respondió");
    snap.refetch();
    setRefreshing(false);
  }, [snap]);

  const rows = useMemo(() => {
    const all = data?.instruments ?? [];
    const q = filters.search.trim().toUpperCase();
    return all.filter(
      (r) =>
        (filters.family === "ALL" || r.family === filters.family) &&
        (!filters.from || r.maturity >= filters.from) &&
        (!filters.to || r.maturity <= filters.to) &&
        (!q || r.ticker.includes(q)),
    );
  }, [data, filters]);

  const selectedRow = data?.instruments.find((r) => r.ticker === selected) ?? null;
  const closeDrawer = useCallback(() => setSelected(null), []);
  const families = FAMILIES.filter((fam) => filters.family === "ALL" || filters.family === fam);
  const reference = data?.reference ?? config?.reference ?? null;

  return (
    <>
      <Header
        theme={theme}
        onTheme={setTheme}
        snapshot={data}
        stale={snap.stale}
        staleReason={snap.staleReason}
        lastOk={snap.lastOk}
        intervalSec={intervalSec}
        onInterval={setIntervalSec}
        onRefresh={refreshNow}
        refreshing={refreshing}
        refreshError={refreshError}
      />
      <Disclaimer text={data?.disclaimer ?? config?.disclaimer ?? FALLBACK_DISCLAIMER} />

      <main className="main">
        {snap.stale && snap.staleReason && (
          <div className="banner banner--stale" role="alert">
            <strong>Datos desactualizados.</strong>
            <span>
              {snap.staleReason}. Se muestran las últimas puntas recibidas
              {data?.feed.last_success ? ` (${f.time(data.feed.last_success)})` : ""}; la app reintenta sola.
            </span>
          </div>
        )}
        {data?.feed.simulated && (
          <div className="banner banner--sim" role="note">
            <strong>Puntas simuladas.</strong>
            <span>
              Los precios y cantidades son generados para probar la app.{" "}
              {data.feed.label.includes("(") ? `${data.feed.label.slice(data.feed.label.indexOf("(") + 1, -1)}. ` : ""}
              Para ver puntas reales cargá en backend/.env las credenciales de Primary o de IOL (ver README). CER y
              A3500:{" "}
              {reference?.source === "BCRA" ? "BCRA en vivo" : `valores de ${reference?.source ?? "respaldo"}`}.
            </span>
          </div>
        )}

        {reference?.tc_dl?.configured === "docta" && reference.tc_dl.error && (
          <div className="banner banner--stale" role="alert">
            <strong>Docta no responde.</strong>
            <span>
              {f.doctaError(reference.tc_dl.error)}.{" "}
              {reference.tc_dl.source === "Docta"
                ? `Se usa el último TC de Docta (${f.date(reference.tc_dl.date)})`
                : "Los dollar linked usan el A3500 del BCRA"}{" "}
              y los instrumentos ya guardados. Revisá DOCTA_CLIENT_ID y DOCTA_CLIENT_SECRET (ver README).
            </span>
          </div>
        )}

        <Controls params={params} onChange={setParams} defaults={defaults} reference={reference} />
        <Filters value={filters} onChange={setFilters} />

        <div className="tabs" role="tablist" aria-label="Vistas">
          {TABS.map((t) => (
            <button
              key={t.key}
              role="tab"
              aria-selected={tab === t.key}
              aria-controls={`panel-${t.key}`}
              id={`tab-${t.key}`}
              onClick={() => setTab(t.key)}
            >
              {t.label}
            </button>
          ))}
          {data && (
            <span className="tabs__meta num">
              Concertación {f.date(data.trade_date)} · CER {f.num(reference?.cer.today, 4)} · TC DL{" "}
              {f.num(data.params.tc, 2)}
              {data.params.tc_overridden
                ? " (manual)"
                : ` (${data.params.tc_source ?? "A3500"} ${f.date(data.params.tc_date)})`}
              {" "}· {data.instruments.length} instrumentos
            </span>
          )}
        </div>

        {!data && (
          <div className="panel empty-state" style={{ marginTop: 16 }}>
            <strong>{snap.error ? "No se pudo conectar con el servidor" : "Cargando puntas…"}</strong>
            {snap.error
              ? `${snap.error}. Verificá que el backend esté corriendo (ver README); la app reintenta cada ${intervalSec} s.`
              : "Esperando la primera respuesta del backend."}
          </div>
        )}

        {data && (
          <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
            {tab === "curvas" &&
              families.map((fam) => (
                <CurveSection
                  key={fam}
                  family={fam}
                  rows={rows.filter((r) => r.family === fam)}
                  params={params}
                  theme={theme}
                  dim={snap.loading && !data}
                  selected={selected}
                  onSelect={setSelected}
                />
              ))}
            {tab === "tabla" && (
              <div style={{ marginTop: 16 }}>
                <InstrumentTable rows={rows} params={params} selected={selected} onSelect={setSelected} />
                <p className="field__hint" style={{ marginTop: 8 }}>
                  Rendimiento según el tipo de instrumento (etiqueta junto al ticker): TNA para tasa fija cero cupón,
                  TIR para tasa fija con cupones, TIR real para CER y TIR en dólares para dollar linked. «!» marca
                  términos estimados sin verificar contra el prospecto. Precios limpios por 100 VN salvo indicación.
                  Ordená con un clic en cada encabezado.
                </p>
              </div>
            )}
            {tab === "cajoneras" && <LadderGrid rows={rows} params={params} onSelect={setSelected} />}
          </div>
        )}
      </main>

      <footer className="footer">
        {data?.disclaimer ?? FALLBACK_DISCLAIMER} Fuente de puntas: {data?.feed.label ?? "—"}
        {data?.feed.usage
          ? ` (${f.num(data.feed.usage.calls, 0)} de ${f.num(data.feed.usage.free_calls_month, 0)} llamadas bonificadas este mes)`
          : ""}
        . Índices: BCRA (CER){reference?.tc_dl?.source === "Docta" ? ", Docta (TC dollar linked)" : ", BCRA (A3500)"}.
        Términos de instrumentos: Docta.
      </footer>

      {selectedRow && (
        <DetailDrawer
          row={selectedRow}
          target={params.target_nominal}
          doctaEnabled={!!config?.docta_configured}
          onClose={closeDrawer}
        />
      )}
    </>
  );
}
