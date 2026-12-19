// IFC → .frag trong Web Worker để giao diện không đứng khi chuyển file lớn.
import { IfcImporter } from "@thatopen/fragments";
import { IFCSPACE } from "web-ifc";

self.onmessage = async ({ data }) => {
  try {
    const importer = new IfcImporter();
    importer.wasm = { path: data.wasmPath, absolute: true };
    // Khối phòng lấp kín mặt cắt và che nội thất: không đưa vào cảnh 3D.
    importer.classes.elements.delete(IFCSPACE);
    const bytes = await importer.process({
      bytes: new Uint8Array(data.ifc),
      progressCallback: (progress) => self.postMessage({ type: "progress", progress }),
    });
    const out = bytes.slice().buffer;
    self.postMessage({ type: "done", frag: out }, [out]);
  } catch (error) {
    self.postMessage({ type: "error", message: String((error && error.message) || error) });
  }
};
