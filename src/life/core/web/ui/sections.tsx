/* A page made of parts other domains bring (설정's cards). A domain registers its part under the key the
   server lists it by (registry.add_settings_section on the server, defineSection in a ui/*.section.tsx
   here); the page draws the keys the server sent, in that order, each with the page's whole data. */
import { useEffect, useState, type ComponentType } from "react";

const parts: Record<string, Record<string, ComponentType<{ data: any }>>> = {};

export function defineSection(page: string, key: string, Component: ComponentType<{ data: any }>) {
  const forPage = (parts[page] = parts[page] || {});
  if (forPage[key]) throw new Error(`section ${page}/${key} twice`);
  forPage[key] = Component;
}

export function Sections({ page, keys, data }: { page: string; keys: string[]; data: any }) {
  return (
    <>
      {keys.map((key) => {
        const Part = parts[page] && parts[page][key];
        return Part ? <Part key={key} data={data} /> : null;
      })}
    </>
  );
}

/* A choice shown at once when it is made, and set again from the server's value when that changes. */
export function useChoice<T>(given: T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(given);
  const said = JSON.stringify(given);
  useEffect(() => setValue(given), [said]); // eslint-disable-line react-hooks/exhaustive-deps
  return [value, setValue];
}
