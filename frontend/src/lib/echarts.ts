// Registro modular de ECharts (solo lo que se usa) con renderer SVG para trazos nítidos.
import * as echarts from "echarts/core";
import { CustomChart, LineChart, ScatterChart } from "echarts/charts";
import { GridComponent, TooltipComponent } from "echarts/components";
import { LabelLayout } from "echarts/features";
import { SVGRenderer } from "echarts/renderers";

echarts.use([ScatterChart, LineChart, CustomChart, GridComponent, TooltipComponent, LabelLayout, SVGRenderer]);

export { echarts };

/** Lee un token CSS del tema actual. */
export function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
