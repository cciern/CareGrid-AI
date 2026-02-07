"use client";

import { CircleMarker, MapContainer, Popup, TileLayer } from "react-leaflet";

import { matchesOverlay, riskColor, riskLabel } from "@/lib/risk";
import type { FacilityRecord, OverlayKey } from "@/lib/types";

type MapPanelProps = {
  facilities: FacilityRecord[];
  selectedOverlay: OverlayKey;
  selectedFacilityId: string | null;
  onSelectFacility: (facilityId: string) => void;
};

export function MapPanel({
  facilities,
  selectedOverlay,
  selectedFacilityId,
  onSelectFacility,
}: MapPanelProps) {
  return (
    <div className="h-[430px] w-full overflow-hidden rounded-2xl border border-slate-200 shadow-sm">
      <MapContainer
        center={[7.9465, -1.0232]}
        zoom={6}
        scrollWheelZoom
        className="h-full w-full"
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        {facilities.map((facility) => {
          const included = matchesOverlay(facility, selectedOverlay);
          const color = riskColor(facility.riskScore);
          const selected = facility.id === selectedFacilityId;
          return (
            <CircleMarker
              key={facility.id}
              center={[facility.lat, facility.lng]}
              radius={selected ? 13 : included ? 11 : 8}
              pathOptions={{
                color,
                fillColor: color,
                fillOpacity: included ? 0.85 : 0.28,
                opacity: included ? 1 : 0.35,
                weight: selected ? 3 : 1,
              }}
              eventHandlers={{
                click: () => onSelectFacility(facility.id),
              }}
            >
              <Popup>
                <div className="space-y-1">
                  <h3 className="font-semibold text-slate-900">{facility.name}</h3>
                  <p className="text-xs text-slate-600">
                    {facility.city}, {facility.country}
                  </p>
                  <p className="text-xs">
                    Risk: <strong>{facility.riskScore}</strong> ({riskLabel(facility.riskScore)})
                  </p>
                  <p className="text-xs text-slate-600">
                    C-section: {facility.hasCSection ? "Yes" : "No"} | Oxygen: {facility.hasOxygenSupply ? "Yes" : "No"}
                  </p>
                </div>
              </Popup>
            </CircleMarker>
          );
        })}
      </MapContainer>
    </div>
  );
}
