"""Tests del módulo financiero.

Los casos de referencia "a mano" tienen la aritmética escrita en cada docstring para que
se puedan verificar con lápiz y papel o con una calculadora de mano.
"""
from __future__ import annotations

import math
from datetime import date

import pytest

from app.finance import (
    BusinessCalendar,
    FxProjection,
    IndexSeries,
    Level,
    MarketContext,
    OrderBook,
    adjust_price,
    evaluate,
    fit_log_curve,
    instrument_from_dict,
    quote_for_primary,
    walk_book,
)
from app.finance.calendar_ar import easter_sunday
from app.finance.daycount import days_30e_360, year_fraction
from app.finance.yields import (
    TimedFlow,
    YieldError,
    macaulay_duration,
    tem_from_tir,
    tir_zero,
    tna_compounded_from_tir,
    tna_zero,
    xirr,
    xnpv,
)

CAL = BusinessCalendar()


# --------------------------------------------------------------------------- TNA
class TestTNA:
    def test_caso_referencia_lecap(self):
        """Caso 1 (a mano): VF = 110, P = 100, 73 días.
        TNA = (110/100 − 1) × 365/73 = 0,10 × 5 = 0,50  → 50,00%
        TIR = 1,10^(365/73) − 1 = 1,1^5 − 1 = 0,61051 → 61,051%
        """
        assert tna_zero(110, 100, 73) == pytest.approx(0.50, abs=1e-12)
        assert tir_zero(110, 100, 73) == pytest.approx(0.61051, abs=1e-12)

    def test_tem_desde_tir(self):
        """TEM = (1 + TIR)^(30/365) − 1; con TIR = 1,1^5 − 1 → TEM = 1,1^(150/365) − 1."""
        assert tem_from_tir(0.61051) == pytest.approx(1.1 ** (150 / 365) - 1, rel=1e-12)

    def test_tna_con_precio_invalido(self):
        with pytest.raises(YieldError):
            tna_zero(110, 0, 30)
        with pytest.raises(YieldError):
            tna_zero(110, 100, 0)


# -------------------------------------------------------------------------- XIRR
class TestXIRR:
    def test_caso_referencia_bono_a_la_par(self):
        """Caso 2 (a mano): cupón anual 10 y amortización 100 a 2 años, precio 100.
        Un bono que cotiza a la par rinde su cupón: TIR = 10,00% exacto.
        Verificación: 10/1,1 + 110/1,1² = 9,0909 + 90,9091 = 100.
        """
        flows = [TimedFlow(1.0, 10.0), TimedFlow(2.0, 110.0)]
        assert xirr(flows, 100.0) == pytest.approx(0.10, abs=1e-10)

    def test_caso_referencia_precio_desde_tir(self):
        """Caso 3 (a mano): mismo bono al 8%.
        P = 10/1,08 + 110/1,08² = 9,259259 + 94,307270 = 103,566529.
        La XIRR sobre ese precio devuelve 8%.
        """
        flows = [TimedFlow(1.0, 10.0), TimedFlow(2.0, 110.0)]
        price = xnpv(0.08, flows)
        assert price == pytest.approx(103.566529, abs=1e-6)
        assert xirr(flows, price) == pytest.approx(0.08, abs=1e-10)

    def test_cero_cupon_coincide_con_formula_cerrada(self):
        flows = [TimedFlow(73 / 365, 110.0)]
        assert xirr(flows, 100.0) == pytest.approx(tir_zero(110, 100, 73), abs=1e-10)

    def test_tir_negativa(self):
        """Precio por encima de la suma de flujos → TIR negativa (habitual en CER corto)."""
        flows = [TimedFlow(0.5, 100.0)]
        r = xirr(flows, 101.0)
        assert r < 0
        assert xnpv(r, flows) == pytest.approx(101.0, abs=1e-9)

    @pytest.mark.parametrize("guess", [-0.95, 0.0, 5.0, 50.0])
    def test_converge_desde_semillas_malas(self, guess):
        flows = [TimedFlow(0.5, 14.75), TimedFlow(1.0, 14.75), TimedFlow(3.5, 114.75)]
        r = xirr(flows, 92.0, guess=guess)
        assert xnpv(r, flows) == pytest.approx(92.0, abs=1e-8)

    def test_tasas_altas(self):
        flows = [TimedFlow(0.1, 200.0)]
        r = xirr(flows, 100.0)
        assert r == pytest.approx(2 ** 10 - 1, rel=1e-9)

    def test_sin_flujos(self):
        with pytest.raises(YieldError):
            xirr([], 100.0)

    def test_tna_equivalente_semestral(self):
        """TIR efectiva 10,25% ⇔ TNA 10% capitalizable semestralmente (1,05² = 1,1025)."""
        assert tna_compounded_from_tir(0.1025, 2) == pytest.approx(0.10, abs=1e-12)

    def test_duration_cero_cupon_es_el_plazo(self):
        flows = [TimedFlow(1.5, 100.0)]
        assert macaulay_duration(flows, 0.3) == pytest.approx(1.5)


# --------------------------------------------------------------- días y calendario
class TestDiasYCalendario:
    def test_30e_360(self):
        """30/11 → 1/12: 30·1 + (1 − 30) = 1 día. 30/11/2026 → 15/2/2027: 360 − 270 − 15 = 75 días."""
        assert days_30e_360(date(2026, 11, 30), date(2026, 12, 1)) == 1
        assert days_30e_360(date(2026, 11, 30), date(2027, 2, 15)) == 75
        assert days_30e_360(date(2026, 5, 31), date(2026, 11, 30)) == 180

    def test_year_fraction_act365(self):
        assert year_fraction(date(2026, 1, 1), date(2027, 1, 1), "ACT/365") == 1.0

    def test_pascuas(self):
        assert easter_sunday(2026) == date(2026, 4, 5)
        assert easter_sunday(2027) == date(2027, 3, 28)

    def test_feriados(self):
        assert CAL.is_holiday(date(2026, 2, 16))  # lunes de carnaval
        assert CAL.is_holiday(date(2026, 4, 3))  # viernes santo
        assert CAL.is_holiday(date(2026, 11, 23))  # 20/11 (viernes) trasladado al lunes
        assert not CAL.is_holiday(date(2026, 11, 20))
        assert CAL.is_holiday(date(2026, 12, 8))

    def test_liquidacion(self):
        assert CAL.settlement_date(date(2026, 11, 27), 1) == date(2026, 11, 30)  # viernes → lunes
        assert CAL.settlement_date(date(2026, 12, 7), 1) == date(2026, 12, 9)  # salta el 8/12
        assert CAL.settlement_date(date(2026, 11, 30), 0) == date(2026, 11, 30)
        assert CAL.settlement_date(date(2026, 11, 29), 0) == date(2026, 11, 30)  # domingo → lunes

    def test_overrides(self):
        cal = BusinessCalendar(add=[date(2026, 12, 7)])
        assert cal.settlement_date(date(2026, 12, 4), 1) == date(2026, 12, 9)


# ---------------------------------------------------------- intereses corridos
BONTE = {
    "ticker": "TEST30",
    "family": "FIXED",
    "kind": "BONTE",
    "issue_date": "2025-05-30",
    "maturity": "2030-05-30",
    "day_count": "30/360",
    "coupon_rate": 0.295,
    "coupon_frequency": 2,
    "settlement_days": 1,
}


class TestInteresesCorridos:
    def test_caso_referencia_30_360(self):
        """Caso 4 (a mano): cupón 29,5% anual semestral, base 30/360, VN 100.
        Último cupón 30/11/2026; liquidación 15/2/2027 → 75 días 30/360.
        Corridos = 100 × 0,295 × 75/360 = 6,145833…
        """
        bond = instrument_from_dict(BONTE)
        assert bond.accrued_interest(date(2027, 2, 15)) == pytest.approx(100 * 0.295 * 75 / 360, abs=1e-12)

    def test_un_dia(self):
        bond = instrument_from_dict(BONTE)
        assert bond.accrued_interest(date(2026, 12, 1)) == pytest.approx(100 * 0.295 / 360, abs=1e-12)

    def test_en_fecha_de_pago_es_cero(self):
        bond = instrument_from_dict(BONTE)
        assert bond.accrued_interest(date(2026, 11, 30)) == 0.0

    def test_cronograma_bonte(self):
        bond = instrument_from_dict(BONTE)
        sched = bond.schedule
        assert len(sched) == 10
        assert sched[0].date == date(2025, 11, 30)
        assert all(f.interest == pytest.approx(14.75) for f in sched)
        assert sched[-1].amortization == pytest.approx(100.0)

    def test_amortizable(self):
        """Bono 10% anual semestral que amortiza 50% en cada uno de los dos últimos cupones."""
        bond = instrument_from_dict(
            {
                "ticker": "AMORT",
                "family": "FIXED",
                "issue_date": "2025-01-15",
                "maturity": "2027-01-15",
                "day_count": "30/360",
                "coupon_rate": 0.10,
                "coupon_frequency": 2,
                "amortizations": [{"date": "2026-07-15", "pct": 50}, {"date": "2027-01-15", "pct": 50}],
            }
        )
        last = bond.schedule[-1]
        assert last.interest == pytest.approx(50 * 0.10 / 2)
        assert bond.residual_value(date(2026, 8, 1)) == pytest.approx(50.0)
        # 15/7 → 15/10 = 90 días 30/360 sobre residual 50
        assert bond.accrued_interest(date(2026, 10, 15)) == pytest.approx(50 * 0.10 * 90 / 360)

    def test_cero_cupon_sin_corridos(self):
        lecap = instrument_from_dict(
            {"ticker": "S1", "family": "FIXED", "issue_date": "2026-05-29", "maturity": "2027-01-29", "redemption": 116.2}
        )
        assert lecap.is_zero_coupon
        assert lecap.accrued_interest(date(2026, 12, 1)) == 0.0


# --------------------------------------------------- precio ponderado por volumen
class TestCajonera:
    ASKS = [Level(101.0, 300_000), Level(101.5, 500_000), Level(102.0, 1_000_000)]

    def test_caso_referencia_vwap(self):
        """Caso 5 (a mano): comprar 1.000.000 VN recorriendo las puntas vendedoras.
        300.000 × 101 + 500.000 × 101,5 + 200.000 × 102 = 101.450.000 → promedio 101,45.
        """
        fill = walk_book(self.ASKS, 1_000_000)
        assert fill.avg_price == pytest.approx(101.45, abs=1e-12)
        assert fill.complete and fill.levels_used == 3

    def test_profundidad_insuficiente(self):
        """2.000.000 VN con 1.800.000 disponibles: (30,3 + 50,75 + 102)M / 1,8M = 101,694444."""
        fill = walk_book(self.ASKS, 2_000_000)
        assert not fill.complete
        assert fill.filled == 1_800_000
        assert fill.avg_price == pytest.approx(183_050_000 / 1_800_000, abs=1e-12)

    def test_un_nivel_alcanza(self):
        fill = walk_book(self.ASKS, 100_000)
        assert fill.avg_price == 101.0 and fill.levels_used == 1

    def test_vacio(self):
        assert walk_book([], 1_000) is None
        assert walk_book(self.ASKS, 0) is None

    def test_normaliza_libro(self):
        book = OrderBook(
            bids=[Level(99.0, 10), Level(99.5, 5), Level(99.5, 5), Level(0, 3), Level(98, 0)],
            asks=[Level(101.0, 1), Level(100.5, 2)],
        )
        assert [l.price for l in book.bids] == [99.5, 99.0]
        assert book.bids[0].size == 10
        assert book.best_ask.price == 100.5
        assert book.mid == pytest.approx(100.0)

    def test_ajuste_oficon(self):
        assert adjust_price(100.0, 0.5) == pytest.approx(100.5)
        assert adjust_price(100.0, -0.25) == pytest.approx(99.75)


# --------------------------------------------------------- valuación por familia
def _ctx(trade: date, cer: float = 200.0, fx: float = 1000.0, infl: float = 0.0, dev: float = 0.0):
    return MarketContext(
        trade_date=trade,
        calendar=CAL,
        cer=IndexSeries({trade: cer}, monthly_growth=infl),
        fx=FxProjection(spot=fx, spot_date=trade, monthly_devaluation=dev),
    )


class TestValuacion:
    def test_lecap_tna(self):
        """Liquidación 1/12/2026 (T+1 desde 30/11). Vence 29/1/2027 → 59 días.
        TNA = (116,2/105 − 1) × 365/59."""
        lecap = instrument_from_dict(
            {"ticker": "S29E7", "family": "FIXED", "issue_date": "2026-05-29", "maturity": "2027-01-29", "redemption": 116.2}
        )
        v = evaluate(lecap, 105.0, _ctx(date(2026, 11, 30)))
        assert v.settle == date(2026, 12, 1) and v.days == 59
        assert v.primary_key == "tna"
        assert v.primary == pytest.approx((116.2 / 105 - 1) * 365 / 59, abs=1e-12)

    def test_valor_tecnico_lecap_acrecentado(self):
        """LECAP emitida 31/7/2026, vence 29/1/2027 (182 días), VF 112,616. Liquidación 1/12/2026
        → 123 días transcurridos: VT = 100 × 1,12616^(123/182)."""
        lecap = instrument_from_dict(
            {"ticker": "S29E7", "family": "FIXED", "issue_date": "2026-07-31", "maturity": "2027-01-29", "redemption": 112.616}
        )
        v = evaluate(lecap, 109.0, _ctx(date(2026, 11, 30)))
        expected = 100 * 1.12616 ** (123 / 182)
        assert v.technical_value == pytest.approx(expected, abs=1e-9)
        assert v.parity == pytest.approx(109.0 / expected)

    def test_bonte_tir_y_tna_equivalente(self):
        bond = instrument_from_dict(BONTE)
        ctx = _ctx(date(2026, 11, 30))
        v = evaluate(bond, 95.0, ctx)
        assert v.primary_key == "tir" and v.secondary_key == "tna"
        assert v.accrued == pytest.approx(100 * 0.295 / 360)
        assert v.dirty == pytest.approx(95.0 + v.accrued)
        assert v.metrics["tna"] == pytest.approx(tna_compounded_from_tir(v.metrics["tir"], 2))
        # ida y vuelta precio → TIR → precio
        assert quote_for_primary(bond, v.primary, ctx) == pytest.approx(95.0, abs=1e-8)

    def test_caso_referencia_cer(self):
        """Caso 6 (a mano): Boncer cero cupón, CER base 100, CER de referencia 200 → coef 2.
        Precio 190 → precio real 95. Vence 365 días después de liquidar.
        TIR real = 100/95 − 1 = 5,2632%.
        """
        boncer = instrument_from_dict(
            {"ticker": "TZXT", "family": "CER", "issue_date": "2025-01-01", "maturity": "2027-12-01", "cer_base": 100.0}
        )
        ctx = _ctx(date(2026, 11, 30), cer=200.0)
        v = evaluate(boncer, 190.0, ctx)
        assert v.days == 365
        assert v.cer_coef == pytest.approx(2.0)
        assert v.primary == pytest.approx(100 / 95 - 1, abs=1e-12)
        # Sin inflación supuesta la TNA nominal proyectada es la simple sobre 200/190.
        assert v.metrics["tna_proy_ars"] == pytest.approx((200 / 190 - 1), abs=1e-12)

    def test_cer_inflacion_proyectada(self):
        boncer = instrument_from_dict(
            {"ticker": "TZXT", "family": "CER", "issue_date": "2025-01-01", "maturity": "2027-12-01", "cer_base": 100.0}
        )
        v0 = evaluate(boncer, 190.0, _ctx(date(2026, 11, 30), infl=0.0))
        v2 = evaluate(boncer, 190.0, _ctx(date(2026, 11, 30), infl=0.02))
        assert v2.metrics["tna_proy_ars"] > v0.metrics["tna_proy_ars"]
        # El pago usa CER(vto − 10 hábiles), posterior al último dato: se proyecta.
        assert boncer.maturity > date(2026, 11, 30)

    def test_caso_referencia_dollar_linked(self):
        """Caso 7 (a mano): DL cero cupón, TC de referencia 1.000, precio 98.000 por 100 VN USD
        → 98 USD. Paga 100 USD a 365 días: TIR USD = 100/98 − 1 = 2,0408%.
        """
        dl = instrument_from_dict(
            {"ticker": "DLT", "family": "DL", "issue_date": "2025-01-01", "maturity": "2027-12-01"}
        )
        ctx = _ctx(date(2026, 11, 30), fx=1000.0, dev=0.0)
        v = evaluate(dl, 98_000.0, ctx)
        assert v.primary_key == "tir_usd"
        assert v.primary == pytest.approx(100 / 98 - 1, abs=1e-12)
        assert v.metrics["tna_proy_ars"] == pytest.approx(100_000 / 98_000 - 1, abs=1e-12)

    def test_dl_devaluacion(self):
        dl = instrument_from_dict(
            {"ticker": "DLT", "family": "DL", "issue_date": "2025-01-01", "maturity": "2027-12-01"}
        )
        ctx = _ctx(date(2026, 11, 30), fx=1000.0, dev=0.015)
        v = evaluate(dl, 98_000.0, ctx)
        ref = CAL.add_business_days(date(2027, 12, 1), -3)
        payoff = 100 * ctx.fx.value(ref)
        assert v.metrics["tna_proy_ars"] == pytest.approx((payoff / 98_000 - 1) * 365 / 365, abs=1e-12)

    def test_price_quote_per(self):
        dl1 = instrument_from_dict(
            {"ticker": "DL1", "family": "DL", "issue_date": "2025-01-01", "maturity": "2027-12-01", "price_quote_per": 1}
        )
        v = evaluate(dl1, 980.0, _ctx(date(2026, 11, 30), fx=1000.0))
        assert v.primary == pytest.approx(100 / 98 - 1, abs=1e-12)

    @pytest.mark.parametrize("family", ["FIXED", "CER", "DL"])
    def test_ida_y_vuelta(self, family):
        raw = {"ticker": "X", "family": family, "issue_date": "2025-01-01", "maturity": "2028-06-30"}
        if family == "CER":
            raw["cer_base"] = 150.0
        if family == "FIXED":
            raw["redemption"] = 180.0
        ins = instrument_from_dict(raw)
        ctx = _ctx(date(2026, 11, 30), cer=880.0, fx=1600.0, infl=0.02, dev=0.015)
        for y in (-0.02, 0.05, 0.3):
            q = quote_for_primary(ins, y, ctx)
            assert evaluate(ins, q, ctx).primary == pytest.approx(y, abs=1e-9)

    def test_vencido(self):
        lecap = instrument_from_dict(
            {"ticker": "OLD", "family": "FIXED", "issue_date": "2026-01-01", "maturity": "2026-12-01", "redemption": 110}
        )
        with pytest.raises(YieldError):
            evaluate(lecap, 100.0, _ctx(date(2026, 12, 1)))


class TestCurva:
    def test_ajuste_log_exacto(self):
        pts = [(d, 0.2 + 0.03 * math.log(d)) for d in (15, 46, 90, 150, 210)]
        fit = fit_log_curve(pts)
        assert fit.a == pytest.approx(0.2) and fit.b == pytest.approx(0.03)
        assert fit.sigma == pytest.approx(0.0, abs=1e-12)

    def test_pocos_puntos(self):
        assert fit_log_curve([(10, 0.1), (20, 0.2)]) is None


def test_aviso_de_unidad_de_precio():
    """Un precio por 1 VN (100 veces menor) se detecta por la paridad contra el valor técnico."""
    from app.services.snapshot import price_warning

    lecap = instrument_from_dict({"ticker": "S29E7", "family": "FIXED", "issue_date": "2026-07-31", "maturity": "2027-01-29", "redemption": 112.616})
    assert price_warning(lecap, 1.01) is None
    assert "unidad de cotización" in price_warning(lecap, 0.0101)
