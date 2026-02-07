"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { riskColor } from "@/lib/risk";
import type { FacilityRecord } from "@/lib/types";

type RiskChartProps = {
  facilities: FacilityRecord[];
};

export function RiskChart({ facilities }: RiskChartProps) {
  const data = facilities
    .map((facility) => ({
      id: facility.id,
      name: facility.name.length > 18 ? `${facility.name.slice(0, 18)}...` : facility.name,
      riskScore: Math.round(facility.riskScore),
      color: riskColor(facility.riskScore),
    }))
    .sort((a, b) => b.riskScore - a.riskScore);

  return (
    <div className="h-72 w-full rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className="mb-3 flex items-center justify-between">
        <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-700">Risk Score by Facility</h3>
        <span className="text-xs text-slate-500">Red = highest risk</span>
      </div>
      <ResponsiveContainer width="100%" height="90%">
        <BarChart data={data} margin={{ top: 10, right: 20, left: 0, bottom: 40 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
          <XAxis dataKey="name" angle={-28} textAnchor="end" interval={0} height={70} fontSize={11} />
          <YAxis domain={[0, 100]} fontSize={12} />
          <Tooltip />
          <Bar dataKey="riskScore" radius={[6, 6, 0, 0]}>
            {data.map((entry) => (
              <Cell key={entry.id} fill={entry.color} />
            ))}
            <LabelList dataKey="riskScore" position="top" fontSize={11} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
