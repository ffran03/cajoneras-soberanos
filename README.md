# Cajoneras de soberanos argentinos

Aplicación web para ver las puntas de compra y venta (precio y cantidad) de los bonos soberanos en pesos y calcular rendimientos a partir de ellas. Cubre tres familias:

- **Tasa fija:** LECAP, BONCAP y BONTE. Rendimiento en TNA, o TIR para los bonos con cupón.
- **CER:** BONCER. Rendimiento en TIR real.
- **Dollar linked:** letras y bonos. TIR en dólares y TNA proyectada en pesos, con el **tipo de cambio que usa la calculadora de Docta** (se actualiza solo).

Los instrumentos salen de `instruments.json` (los 19 revisados a mano) más **todo el catálogo de tasa fija, CER y dollar linked de Docta**, que la app baja sola (ver [Catálogo automático](#catálogo-automático-de-docta)).

Además permite:

- Calcular el **rendimiento del volumen en caja**: el precio promedio de comprar o vender un nominal objetivo recorriendo las puntas.
- Aplicar un **ajuste de oficón** (porcentaje sobre la compra, la venta o el punto medio) y ver cuánto cambia el rendimiento. Se aplica mientras se escribe y se ve en las tres vistas: columnas *Precio aj.* y *aj.* en las tablas de **Curvas**, grupo *Oficón* en **Tabla**, "aj." en **Cajoneras** y el rombo en los gráficos.
- Ver la **curva por familia** con ajuste logarítmico y una banda de ±1σ.
- Usar **modo claro y oscuro**, con la marca de Facimex.

> **Aviso.** Los datos pueden tener demora. Los cálculos son orientativos y no constituyen asesoramiento financiero ni una recomendación de inversión. La app muestra este aviso siempre.

---

## Inicio rápido

Requisitos: Python 3.11 o superior y Node 20 o superior.

```powershell
# Windows (PowerShell)
.\iniciar.ps1
```
```bash
# macOS / Linux / Git Bash
./iniciar.sh
```

El script hace todo lo necesario para arrancar:

1. Crea el entorno virtual.
2. Instala las dependencias.
3. Copia `.env.example` a `.env` si todavía no existe.
4. Compila el frontend.
5. Levanta la app en **http://localhost:8000**.

Sin configurar nada, la app arranca con **puntas simuladas** (con la leyenda "SIMULADO" visible) y con **CER y A3500 reales del BCRA**.

### Puntas reales con Primary

1. Conseguí un usuario de Primary API:
   - **Para probar:** registrate gratis en reMarkets (`remarkets.primary.ventures`). Usás la URL `https://api.remarkets.primary.com.ar`, que ya es la de `.env.example`. El mercado es de simulación: sirve para probar la conexión, pero no son puntas reales de BYMA.
   - **Para puntas reales:** el usuario y la URL de producción los da el **ALyC** con el que operás, si trabaja con la plataforma de Primary (Matriz / xOMS). Pedí "usuario de API de Primary" a la mesa o a sistemas del ALyC.
2. En `backend/.env` poné `MARKET_SOURCE=primary` y completá `PRIMARY_USERNAME`, `PRIMARY_PASSWORD` y, en producción, `PRIMARY_BASE_URL`.
3. Confirmá con el ALyC el formato del símbolo para T+1. La app arma `MERV - XMEV - {ticker} - 24hs`; si es otro, cambialo en `PRIMARY_SETTLEMENT_CODES`.
4. Reiniciá la app. La cabecera pasa de "SIMULADO" a "Primary API".

### Puntas reales con IOL

1. Habilitá la API en tu cuenta de IOL. La documentación actual dice que alcanza con tener la cuenta activa; la anterior pedía activarla en *Mi cuenta > Personalización > APIs*.
2. En `backend/.env` poné `MARKET_SOURCE=iol` y completá `IOL_USERNAME` e `IOL_PASSWORD` con el usuario y la contraseña de la cuenta. Escribilos directamente en el archivo, no hace falta pasarlos por ningún otro lado.
3. Reiniciá la app. La cabecera pasa de "SIMULADO" a "IOL Inversiones".

Si faltan las credenciales de la fuente elegida, la app sigue funcionando con puntas simuladas y explica qué falta en el aviso.

### Usarla online, con solo un link (Render)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/ffran03/cajoneras-soberanos)

1. Tocá el botón y entrá a Render con tu cuenta de GitHub. El plan es gratuito.
2. Render lee `render.yaml` y te pide cinco valores: `IOL_USERNAME`, `IOL_PASSWORD`, `DOCTA_CLIENT_ID`, `DOCTA_CLIENT_SECRET` y `ACCESS_KEY`. Copialos de tu `backend/.env`. La `ACCESS_KEY` es la clave del link: solo letras y números.
3. Confirmá la creación. La primera vez tarda unos minutos en construirse.
4. Abrí `https://<nombre-del-servicio>.onrender.com/?clave=<ACCESS_KEY>`. El navegador recuerda la clave, así que después alcanza con la dirección sin `?clave=`.

Cosas a tener en cuenta del plan gratuito:
- Si nadie la usa por 15 minutos se duerme, y la primera carga tarda cerca de un minuto.
- Al despertar pide las puntas una vez. Después, solo con el botón.
- Cada cambio que se sube a GitHub se publica solo (`autoDeployTrigger: commit`).

### Usarla desde otra compu

**Misma red (Wi-Fi o cable):** arrancala con `.\iniciar.ps1 -Red` (o `./iniciar.sh --red`). El script muestra la dirección, por ejemplo `http://192.168.1.3:8000`, que se abre desde el navegador de cualquier compu de la red. La app no tiene usuario ni contraseña: usá `-Red` solo en redes de confianza.

**Otra compu, instalando la app:**

1. Instalá [Python 3.11+](https://www.python.org/downloads/) y [Node 20+](https://nodejs.org/).
2. Descargá el código: `git clone https://github.com/ffran03/cajoneras-soberanos.git`, o el ZIP desde GitHub (*Code > Download ZIP*).
3. Copiá `backend/.env.example` como `backend/.env` y completá tus credenciales. Ese archivo nunca se sube a GitHub.
4. Corré `.\iniciar.ps1` y abrí http://localhost:8000.

**Desde fuera de tu red:** instalá [Tailscale](https://tailscale.com/) (gratis para uso personal) en las dos compus, arrancá la app con `-Red` y abrila con la IP de Tailscale (`http://100.x.y.z:8000`).

### Actualizar puntas

- **Manual (por defecto, `REFRESH_SECONDS=0`):** las puntas se piden solo al arrancar y con el botón **Actualizar puntas**, que consulta la fuente en el momento (también con el mercado cerrado) y espera la respuesta. La cabecera muestra "Puntas del hh:mm:ss".
- **Automático (`REFRESH_SECONDS` > 0):** el backend consulta cada N segundos, **solo en horario de mercado** (`MARKET_HOURS`, 10:30–17:05, días hábiles).
- **Clave de acceso (`ACCESS_KEY`):** si está definida, la app solo abre con el link `?clave=...`, y el navegador la recuerda con una cookie.
- **Contador:** con IOL, el pie de página muestra las llamadas del mes contra las 25.000 que IOL bonifica según su página de tarifas.

### Desarrollo (con recarga en caliente)

```bash
# Terminal 1 — backend
cd backend
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt   # (bin/python en macOS/Linux)
cp .env.example .env
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000

# Terminal 2 — frontend (Vite redirige /api al :8000)
cd frontend
npm install
npm run dev        # http://localhost:5173
```

### Tests

```bash
cd backend
.venv/Scripts/python -m pytest -q        # 104 tests
cd ../frontend && npm run typecheck
```

---

## Fuentes de datos

### Puntas (cajonera)

| Fuente | Estado | Detalle |
|---|---|---|
| **IOL Inversiones** (InvertirOnline) | **Implementada** (`MARKET_SOURCE=iol`) | API oficial con libro de órdenes (`/depth`). Se usa con el usuario y la contraseña de la cuenta. Ver más abajo. |
| **Primary API** (Matba Rofex / xOMS del ALyC) | **Implementada** (`MARKET_SOURCE=primary`) | Profundidad de puntas con credenciales que da el ALyC. Ver más abajo. |
| **Simulada** | **Por defecto** (`MARKET_SOURCE=demo`) | Arma la cajonera a partir de una curva de referencia, usando los mismos términos y fórmulas que los datos reales. **No usar para operar.** |
| Docta Capital | No sirve para puntas | La documentación dice textualmente: *"En bonos no hay precios de mercado, OHLC ni volumen operado"*. Lo confirmé con credenciales reales: `/bonds/yields/{symbol}/intraday` devuelve solo `tir`, `tna`, `tna_30_360`, `tem`, `duration`, `dtm` y `margen`. |
| BYMADATA (open.bymadata.com.ar) | No se usa | No tiene API documentada y devuelve **HTTP 403** con una página anti-bots a los pedidos automatizados. |
| BYMA Market Data API | No implementada | Requiere homologación y contrato con BYMA. |

**IOL Inversiones.** Se usa la API actual documentada en `developers.iolinversiones.com` (OpenAPI 1.0.0). La API anterior en `api.invertironline.com` ya no documenta endpoints de cotización.

- **Token:** `POST https://api.iolinversiones.com/auth/token` con JSON `{"grant_type": "password", "username", "password"}`. La respuesta viene en el sobre `{meta, data, error}` con `data.access_token`, `refresh_token` y `expires_in`. El access token dura 15 minutos: la app lo renueva un minuto antes con `{"grant_type": "refresh_token", "refresh_token"}` y, si eso falla, vuelve a hacer login. Ante un 401 renueva y reintenta una vez.
- **Puntas:** `GET /broker/market-data/{símbolo}/depth?market=BCBA&term=T1`, con `data.bids` y `data.asks` como listas de `{position, price, size}`. Verifiqué que el endpoint existe: sin token responde 401 con el sobre documentado.
- **Plazo:** `term` admite solo `T0` y `T1` (`IOL_SETTLEMENT_TERMS`). Un instrumento configurado en T+2 muestra un error en lugar de puntas.
- **Por ticker:** un 404 (símbolo inexistente en IOL) marca ese bono como "sin puntas" sin cortar el resto. Un 429 se informa como límite de pedidos y el servicio espera más entre ciclos.
- **Pedidos:** uno por ticker en cada refresco (19 tickers cada 10 s), con hasta `IOL_MAX_CONCURRENCY` en paralelo. La documentación no publica límites; si aparecen 429, subí el intervalo en la cabecera.
- **No documentado:** cuántos niveles devuelve el libro (el ejemplo muestra uno por lado), la unidad de `size` (se asume valor nominal), la unidad de `price` (se asume por 100 VN, como BYMA) y el huso horario de `last_updated` (no se usa). Para detectar una unidad de precio equivocada, cada bono compara el precio con su valor técnico: si la paridad sale de 0,4–2,5, la tabla muestra "revisar precio".

**Primary API.** Se usan solo los endpoints de la *Documentación Primary API* (`apihub.primary.com.ar/assets/docs/Primary-API.pdf`):

- **Token:** `POST {base}/auth/getToken` con los headers `X-Username` y `X-Password`. El token vuelve en el header `X-Auth-Token` y dura 24 hs. La app lo renueva a las 23 hs y también ante un 401.
- **Puntas:** `GET {base}/rest/marketdata/get?marketId=ROFX&symbol=…&entries=BI,OF,LA&depth=N`. `BI` son las compras, `OF` las ventas y `LA` el último operado.
- **Símbolo:** se arma con `PRIMARY_SYMBOL_TEMPLATE`, por defecto `MERV - XMEV - {ticker} - {settlement}`. El documento solo muestra el sufijo `CI` (por ejemplo `MERV - XMEV - AL30 - CI`). **El sufijo `24hs` para T+1 hay que confirmarlo** y se configura en `PRIMARY_SETTLEMENT_CODES`.

### Docta Capital (flujos y validación)

Base `https://api.doctacapital.com.ar`, con OAuth2 *client credentials*. Las credenciales se generan en Docta Terminal. Se usan solo estos endpoints documentados:

| Uso | Endpoint |
|---|---|
| Token | `POST /api/v1/auth/token` con un JSON `{grant_type: "client_credentials", client_id, client_secret, scope}` |
| Flujos por 100 VN | `GET /api/v1/bonds/analytics/{symbol}/cashflow?nominal_units=100` |
| Catálogo | `GET /api/v1/bonds/instruments?sub_asset_class=…` |
| Validación cruzada | `POST /api/v1/analytics/bonds/pricer` con `{ticker, target:"price", value, settlement_entry, operation_date}` |

- **Sincronizar flujos:** `python -m app.scripts.sync_docta [TICKERS…]` (en `backend/`, con el venv activo). Escribe `app/data/instruments.docta.json`. El plan Basic permite **15 pedidos por día** (los planes superiores, más), y el script se detiene ante un HTTP 429.
- **Cuándo se usan esos flujos:** con `USE_DOCTA_FLOWS=true`, el backend los usa **solo si confirman la estructura estimada**: mismo vencimiento (±5 días) y totales de interés y amortización dentro del 2%. En ese caso aportan las fechas de pago ajustadas por días hábiles y el bono queda verificado (los CER siguen con "!" porque el CER base no viene en el cashflow). Si no coinciden, se mantiene el cronograma estimado y la diferencia aparece en el detalle del bono.
- **Resultado de la sincronización del 30/11/2026:**
  - **TY30P:** confirmado. Cupón 29,5% semestral y vencimiento **30/05/2030**.
  - **TZXD6, TZX27, TZXD7, TZX28:** flujos confirmados; el CER base sigue estimado.
  - **LECAP y BONCAP:** el interés capitalizado no viene en `interest_amount` (que es 0) sino en `adj_interest_amount` y `cash_flow`: S29E7 = 111,684903 y T15E7 = 161,103773, iguales a los de `instruments.json` (revisado el 01/12/2026). El script de esta sección lee `interest_amount`, por eso esos flujos no se usan; el catálogo automático sí lee el campo correcto.
  - **TX28:** el endpoint de flujos calcula el interés sobre el 100% del VN aun después de las amortizaciones. La calculadora de Docta, en cambio, da un valor técnico idéntico al de nuestro cronograma (interés sobre saldo residual, 30/360), que es el que se usa.
- **CER base:** sale del campo `cer_issue_date` de la calculadora de Docta. Por ejemplo, el TZX27 tiene 200,38801458912; el estimado era 271,44.
- **Control cruzado:** a igual precio, nuestra TNA de la S29E7 y la TIR real del TZX27 coinciden con la calculadora de Docta con 0,00 pb de diferencia. El CER de referencia (16/11/2026: 871,325) también coincide.
  - **DL (D15E7, D29E7, D31M7, D10Y7, TZV27, TZV28, TZVD8):** confirmados. Pagan 100 USD por 100 VN al vencimiento.
- **Validar:** en el detalle de cada bono, el botón *Comparar con la calculadora de Docta* llama a `GET /api/validate/{ticker}`. Envía nuestro precio sucio a la calculadora y muestra TIR, TNA, TEM y corridos lado a lado.

### Catálogo automático de Docta

Con credenciales de Docta, la app suma sola **todos** los instrumentos de tasa fija (`FIXED_RATE`), CER y dollar linked (`DOLLAR_LINKED`) del catálogo de Docta, además de los de `instruments.json` (que tienen prioridad para el mismo ticker).

- **Cuándo:** al arrancar y cada `DOCTA_CATALOG_REFRESH_HOURS` (24 h). La lista se pide siempre (3 pedidos), pero los flujos solo se piden para los tickers nuevos, los que dieron error y los no verificados con más de 3 días. Se guarda en `app/data/instruments.catalog.json`.
- **Pedidos:** 2 por instrumento nuevo (cashflow + calculadora), 3 si hace falta calibrar la capitalización. La primera vez son unos 60, espaciados 0,3 s.
- **Render:** el disco se borra al reiniciar. Conviene bajar el catálogo en tu compu con `python -m app.scripts.sync_docta --catalogo` y subir `instruments.catalog.json` a GitHub: así cada arranque pide solo la lista.
- **Forzar:** `POST /api/docta/sync?force=true`, o `--catalogo --forzar` en el script.

Cómo se arma cada instrumento (`app/services/docta_catalog.py`):

| Dato | De dónde sale |
|---|---|
| Amortización | `capital` del cashflow (por 100 VN). |
| Interés, tasa fija | `adj_interest_amount` (en LECAP/BONCAP es VF − 100). |
| Interés, CER y DL | `adj_interest_amount / coeficiente`. `interest_amount` calcula el cupón sobre el 100% del VN aun después de amortizar (TX28, DICP); el ajustado usa el saldo residual. |
| CER base | `cer_issue_date` de la calculadora. |
| VF de LECAP/BONCAP | `100 × (1 + TEM)^meses` (30/360 desde la emisión), que reproduce el `cash_flow` de Docta en S29E7 y T15E7. Si Docta informa otro valor, se usa el de la TEM y el bono queda con "!". |

**Control:** con los flujos armados se calcula el precio a la TIR enviada a la calculadora y se compara con el precio de Docta. Si difieren más de 0,5%, el bono queda con "!" y la diferencia aparece en sus notas. La tolerancia cubre que Docta cuenta el plazo desde la concertación y la app desde la liquidación (un día de diferencia). La calculadora real devuelve algunos campos con erratas (`settlment_date`, `cer_settlment_date`, `accured_interest`); `pricer_fields` los copia con el nombre correcto.

**Primera sincronización real (01/12/2026):** 26 instrumentos nuevos, 22 verificados contra la calculadora y 4 con "!" (los de abajo); 3 vencidos el 30/11 omitidos.

**Casos encontrados el 01/12/2026:**
- **S16F7 y S16L7** (LECAP recién emitidas): Docta informa un VF con interés simple anual (100,46 y 101,57). Con la TEM capitalizada dan 105,67 y 120,44: se usan estos y quedan con "!".
- **TTD26** (dual): el cashflow paga 180,90 y la calculadora 100. Se usa el cashflow y queda con "!".
- **DICP** (y en general Discount y Cuasipar): la calculadora aplica un factor de 1,2692 sobre los flujos del cashflow (la capitalización de intereses hasta 2013, que el cashflow no muestra). La app pide una segunda TIR y, si el factor es el mismo (1,26923 y 1,26907), lo aplica y el bono queda verificado.
- **CUAP** (Cuasipar): la calculadora da precios mayores que los del cashflow, pero el factor no es fijo (1,27 a TIR 4%, 1,33 a 8%, 1,40 a 12%), así que no es solo la capitalización y no se calibra. Se usa el cashflow y queda con "!". DIP0, PAP0 y PARP sí quedaron verificados (DIP0 con el mismo factor que DICP).
- **DICPD**: misma emisión que DICP en dólares; se omite.

### TC de los dollar linked

Por defecto (`DL_FX_SOURCE=docta`) los DL usan el **`tc_oficial` de la calculadora de Docta**: el mismo con el que Docta calcula la TIR en dólares (01/12/2026: 1.610). Se pide al arrancar, cada `DOCTA_FX_REFRESH_MINUTES` (60) y con **Actualizar puntas**, con una consulta a la calculadora. Si Docta no responde, se usa el último valor guardado y, si no hay ninguno, el A3500 del BCRA; la app muestra un aviso con el error. El campo *Tipo de cambio dollar linked* sigue aceptando un valor manual. Con `DL_FX_SOURCE=bcra` se vuelve al A3500.

### BCRA (CER y tipo de cambio)

API Estadísticas Monetarias **v4.0** (la v3.0 responde 410). Se usa `GET https://api.bcra.gob.ar/estadisticas/v4.0/monetarias/{id}?desde=…&hasta=…` con dos variables:

- **CER:** variable 30.
- **A3500:** variable 5, el tipo de cambio mayorista de referencia.

Funcionamiento:

- Se refresca cada 6 hs y se guarda en caché en `app/data/cache/reference.json`.
- Si el BCRA no responde y no hay caché, se usan los valores de respaldo de `.env`.
- El BCRA publica el CER por adelantado, hasta el día 6 del mes siguiente aproximadamente.

### Términos de los instrumentos

El archivo `backend/app/data/instruments.json` contiene, por ticker:

- Vencimiento, VN, convención de días y T+n.
- Cupón y frecuencia, amortizaciones y valor final.
- CER base, rezagos y base de cotización.

**Ninguno está marcado como verificado.** Los valores finales de las LECAP y BONCAP y los CER base son **estimados**. La UI lo marca con "!" y en el detalle. Antes de operar hay que corregirlos con el prospecto o sincronizar los flujos con Docta. Los tickers son los de la imagen de referencia más los Boncer habituales.

---

## Convenciones de cálculo

Todo vive en `backend/app/finance/`, un módulo puro y testeado.

| Tema | Convención |
|---|---|
| Precio | Las puntas son **precios limpios** por `price_quote_per` VN (por defecto 100). **Sucio = limpio + intereses corridos.** |
| Liquidación | T+n hábiles desde la fecha de concertación, con fines de semana y feriados nacionales calculados por regla (Ley 27.399, Pascua). Los puentes turísticos se agregan en `data/holidays_ar.json`. |
| Días al vencimiento | Días corridos entre la **liquidación** y el vencimiento. |
| Corridos | Residual × tasa × fracción de año según la convención del bono (ACT/365, ACT/360 o 30E/360) desde el último cupón. Con flujos de Docta: lineal sobre el próximo cupón. Cero cupón: 0 (la capitalización ya está en el precio). |
| **TNA tasa fija cero cupón** | `((VF / P) − 1) × 365 / días`, con P sucio (igual al limpio). |
| **TIR** | Efectiva anual con **XIRR**: `P = Σ CF / (1+TIR)^(días/365)`. Ver detalle abajo. |
| TNA equivalente (con cupones) | `((1+TIR)^(1/f) − 1) × f`, con f la frecuencia de cupón. La tabla marca "TIR" y la curva marca "TNA eq.". |
| TEM | `(1+TIR)^(30/365) − 1`. |
| **CER** | Ver detalle abajo. |
| **Dollar linked** | Ver detalle abajo. |
| **Volumen en caja** | Para comprar se recorren las ventas de menor a mayor precio, y para vender las compras de mayor a menor, hasta el nominal objetivo. El rendimiento se calcula sobre el precio promedio ponderado. Si la profundidad no alcanza, se informa "parcial" con el porcentaje cubierto. |
| **Oficón** | `precio ajustado = referencia × (1 + %/100)` sobre el precio limpio de compra, venta o punto medio. **+0,50 sube el precio y baja la tasa.** Δ = rendimiento ajustado − rendimiento sin ajuste, en pb. Si falta la punta pedida, se usa otra y la UI lo avisa. |
| Spread de tasa | Rendimiento de la compra − rendimiento de la venta, en pb. |
| Curva | Mínimos cuadrados `y = a + b·ln(días)` sobre el rendimiento del punto medio de los bonos filtrados. La banda es ±σ de los residuos (n−2 grados de libertad), con un mínimo de 3 bonos. |
| Valor técnico | Residual + corridos. Para cero cupón capitalizable: `VN·(VF/VN)^(transcurrido/plazo)`. Paridad = sucio / VT. |

**Detalle de la TIR (XIRR).** Se resuelve con Newton-Raphson usando la derivada analítica, con criterio de convergencia `|f(r)| ≤ 1e-10·max(1,P)` y `|Δr| ≤ 1e-12`, en hasta 100 iteraciones. Si Newton no converge, se pasa a bisección.

**Detalle de CER:**

1. Coeficiente = `CER(liquidación − 10 hábiles) / CER base`.
2. **TIR real:** XIRR de los flujos en unidades CER contra `precio sucio / coeficiente`.
3. **Proyección en pesos:** los flujos se ajustan por `CER(pago − 10 hábiles)`. Más allá del último dato publicado, el CER se proyecta con la **inflación mensual supuesta**: `CER·(1+π)^(días/30,42)`.

**Detalle de dollar linked:**

1. **TIR USD:** flujos en USD contra `precio sucio / TC de referencia`. El TC de referencia es el `tc_oficial` de la calculadora de Docta (o el A3500 del BCRA si Docta nunca respondió, o un valor manual).
2. **TNA proyectada en pesos:** se paga `USD × TC(pago − 3 hábiles)`, con el TC proyectado según la **devaluación mensual supuesta**.

---

## API del backend

Todos los porcentajes de los parámetros van en %.

| Endpoint | Descripción |
|---|---|
| `GET /api/snapshot?target_nominal&adj_pct&adj_side=bid\|ask\|mid&cer_infl&dl_dev&tc` | Puntas, rendimientos por punta, volumen en caja, ajuste, curvas, estado de la fuente y referencias. |
| `GET /api/config` | Valores por defecto, fuente, aviso y referencias. |
| `GET /api/instruments`, `GET /api/instruments/{ticker}` | Términos y cronograma de flujos. |
| `POST /api/refresh` | Fuerza un refresco de puntas y del TC de Docta. |
| `POST /api/docta/sync?force=false` | Vuelve a pedir el catálogo de Docta (con `force=true`, también los instrumentos ya guardados). |
| `GET /api/validate/{ticker}?side=mid` | Comparación con la calculadora de Docta (requiere credenciales). |
| `GET /api/health` | Estado del servicio. |

**Refresco y estado "desactualizado":**

- El backend consulta la fuente cada `REFRESH_SECONDS` (10 s por defecto).
- Ante un error reintenta hasta `MAX_RETRIES` veces con espera exponencial. Si las fallas siguen, espera más entre ciclos, hasta 60 s.
- Conserva el último dato bueno de cada ticker.
- La UI muestra **"Datos desactualizados"** en tres casos:
  - el backend no obtuvo datos en `STALE_AFTER_SECONDS` (por defecto 3 × refresco);
  - el navegador no recibe respuestas;
  - un ticker tiene datos viejos.
- La frecuencia de la pantalla se elige en la cabecera (5, 10, 30 o 60 s).

---

## Tests y casos de referencia

Están en `backend/tests/`. Los casos de referencia tienen la aritmética escrita en el docstring de cada test, para verificarla a mano:

1. **TNA de una LECAP:** VF 110, P 100, 73 días → TNA = 0,10 × 365/73 = **50,00%**. TIR = 1,1⁵ − 1 = **61,051%**.
2. **XIRR de un bono a la par:** cupón 10 anual, 2 años, precio 100 → **TIR 10,00%**.
3. **Precio desde la TIR:** el mismo bono al 8% → 10/1,08 + 110/1,08² = **103,566529**, y la XIRR vuelve al 8%.
4. **Intereses corridos 30/360:** 29,5% semestral, del 30/11/2026 al 15/2/2027 son 75 días → 100 × 0,295 × 75/360 = **6,145833**.
5. **VWAP:** 300 mil a 101, 500 mil a 101,5 y 200 mil a 102 → **101,45**. Con 2 M pedidos y 1,8 M disponibles → 101,694444, marcado como parcial.
6. **TIR real CER:** coeficiente 2, precio 190 → precio real 95, a 365 días → **5,2632%**.
7. **TIR USD de un DL:** TC 1.000, precio 98.000 → 98 USD, a 365 días → **2,0408%**.
8. **Valor técnico de una LECAP:** `100 × 1,12616^(123/182)`.

Hay más tests sobre el calendario, el ida y vuelta precio↔TIR en las tres familias, la convergencia de XIRR desde semillas malas y las TIR negativas. También cubren los clientes de Primary, Docta y BCRA con transportes HTTP simulados, usando el ejemplo de respuesta del PDF de Primary. Por último, prueban los reintentos y el estado desactualizado del polling y la API completa con la fuente simulada.

---

## Supuestos

- Si no hay credenciales de Primary, la fuente por defecto es la **simulada**. La UI lo indica siempre.
- **Liquidación T+1 (24 hs)** para todos los instrumentos. Se puede cambiar por instrumento con `settlement_days` (0, 1 o 2).
- La **cantidad** de las puntas es valor nominal. En los DL es VN en USD. Con IOL esto no está documentado (`size`).
- Precios cotizados **por 100 VN**, también los DL (en pesos por 100 USD de VN). Si BYMA cotiza algún DL por 1 VN, se cambia `price_quote_per` a 1.
- **Rezagos:** el CER se toma 10 hábiles antes de la liquidación y del pago. El A3500 de pago se toma 3 hábiles antes del vencimiento.
- **TNA equivalente** de los bonos con cupón: capitalizable a la frecuencia de cupón (para el TY30P, semestral).
- **Convención de días** de la TIR y la TNA: ACT/365. Los cupones se devengan con la convención de cada bono.
- **Fecha de concertación:** hoy en hora argentina (UTC−3), o el próximo hábil.
- **Supuestos por defecto de la UI:** inflación del 2% mensual y devaluación del 1,5% mensual. La UI muestra al lado la inflación implícita en el último CER publicado.

## Limitaciones y puntos a confirmar

- **Más instrumentos, más pedidos a IOL:** cada "Actualizar puntas" pide un libro por ticker; con el catálogo completo son unos 45 en lugar de 19. Los tickers que IOL no tiene aparecen "sin puntas".
- **Términos:** los 19 instrumentos de `instruments.json` están verificados con Docta (flujos y calculadora, 30/11/2026). Las fechas de emisión de las LECAP y BONCAP siguen estimadas, pero solo afectan el valor técnico que se muestra, no los rendimientos. La imagen de referencia muestra **TY30P con vencimiento el 31/05/2027**; Docta confirma que vence el 30/05/2030. No se incluyó **TMVE8D** porque no se pudieron identificar sus términos.
- **IOL y D29E7:** IOL responde 404 para D29E7 en BCBA T1, así que ese bono aparece "sin puntas".
- **IOL:** cantidad de niveles, unidad de `size` y `price`, y límites de pedidos no documentados (ver arriba).
- **Primary:** falta confirmar el sufijo de símbolo para T+1 y la URL de producción del ALyC. La profundidad máxima disponible depende del permiso de market data de cada usuario.
- **Docta:**
  - la documentación tiene inconsistencias: `"C.I"` vs `CI`, la barra final en `/auth/token/` y erratas en los campos (`accured_interest`, `settlment_date`, que se usan tal cual);
  - no aclara si `interest_amount` y `capital` vienen sin ajustar en los bonos CER (se supone que sí) ni en qué moneda vienen los DL;
  - tampoco documenta encabezados de rate limit.
- **Feriados:** se calculan por regla. Los días no laborables con fines turísticos y los cierres puntuales de BYMA hay que cargarlos a mano en `holidays_ar.json`.
- **No se modelan:**
  - fechas de corte de cupón (ex-cupón) distintas a la fecha de pago;
  - bonos con tasa variable (BADLAR, TAMAR) ni duales;
  - comisiones ni derechos de mercado.
- La curva ajustada es descriptiva (log-lineal). No es un modelo de valuación.
- El frontend pesa unos 700 kB sin comprimir, sobre todo por ECharts.
- `package.json` fija `rollup` en 4.69.0 porque el tarball 4.69.1 devolvía 404 en el registro al momento de instalar. npm puede advertir que el *postinstall* de esbuild está bloqueado por `allow-scripts`; el build funciona igual.

## Diseño

- **Marca:** se aplica el Brandbook Facimex 2022.
  - Paleta: azul `#07205d`, celeste `#0ca6ff` y grises.
  - Tipografía Montserrat, incluida localmente con `@fontsource`.
  - Logo vectorial extraído del manual: versión original sobre fondo claro y versión blanca sobre azul u oscuro, como indica el manual.
  - Línea de degradé celeste → azul bajo la cabecera.
- **Gráficos:** compra, venta y ajustado tienen colores validados para daltonismo en los dos modos con el validador del skill *dataviz*. El ajustado además usa forma de rombo como segunda codificación. Las marcas son finas, la grilla es de línea fina y cada gráfico tiene leyenda, etiquetas por ticker, tooltip y una tabla gemela.
- **Estructura:** sigue la imagen de referencia. Cada familia tiene su título con barra de color, el gráfico de curva con banda ±1σ y, al lado, una tabla con encabezado azul.
- **Enlaces directos:** `#curvas`, `#tabla`, `#cajoneras` y `?bono=TICKER`.

## Estructura

```
backend/
  app/finance/      módulo puro: daycount, calendar_ar, instruments, indices, yields, orderbook, analytics
  app/providers/    iol.py, primary.py, demo.py, docta.py, bcra.py
  app/services/     market.py (polling), reference.py (BCRA), snapshot.py (respuesta de la API)
  app/scripts/      sync_docta.py
  app/data/         instruments.json, holidays_ar.json, cache/
  tests/            test_finance.py, test_providers.py, test_api.py
frontend/
  src/components/   Header, Controls, Filters, CurveSection, YieldChart, InstrumentTable,
                    OrderBookLadder, LadderGrid, DetailDrawer, Logo
  src/hooks/        useSnapshot (polling + desactualizado), useLocalStorage (escenarios, tema)
  src/lib/          api, types, format (es-AR), curve, echarts
  src/styles/       tokens.css (marca + paleta validada), app.css
```
