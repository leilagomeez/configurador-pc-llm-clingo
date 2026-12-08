% Precios de PcComponentes (España) consultados el 30/11/2026,
% salvo los productos cuya ficha indica otra fecha o vendedor.
% Los importes se guardan en centimos de euro. No incluyen gastos de envio.
% cpu(id, socket, precio_centimos).
% placa(id, socket, tipo_ram, precio_centimos).
% ram(id, tipo_ram, capacidad_gb, precio_centimos).
% ssd(id, interfaz, capacidad_gb, precio_centimos).
% gpu(id, vram_gb, longitud_mm, fuente_recomendada_w, conector, precio_centimos).
% fuente(id, potencia_w, formato, longitud_mm, precio_centimos).
% caja(id, longitud_max_gpu_mm, longitud_max_fuente_mm, precio_centimos).

% 100-100000927BOX | https://www.pccomponentes.com/procesador-amd-ryzen-5-5600-3-5ghz-box
cpu(cpu_a, am4, 14758).
% 100-100001015BOX | https://www.pccomponentes.com/procesador-amd-ryzen-5-7600-3-8-5-1-ghz-box
cpu(cpu_b, am5, 22008).
% 911-7C56-06S | https://www.pccomponentes.com/placa-base-msi-b550-a-pro-b550-am4-ddr4-atx-gigabit-lan-m-2-crossfirex
placa(placa_a, am4, ddr4, 13998).
% B650 EAGLE | https://www.pccomponentes.com/placa-base-gigabyte-b650-atx-am5-b650-eagle-ddr5-pcie-5-0-usb-3-2-gen2-lan-gbe
placa(placa_b, am5, ddr5, 11499).
% KF432C16BBK2/16 | https://www.pccomponentes.com/kingston-fury-beast-ddr4-3200-mhz-16gb-2x8gb-cl16
ram(ram_a, ddr4, 16, 21499).
% KF556C40BBK2-16 | https://www.pccomponentes.com/kingston-fury-beast-ddr5-5600mhz-16gb-2x8gb-cl40
ram(ram_b, ddr5, 16, 38137).
% KF432C16BBK2/32 | https://www.pccomponentes.com/kingston-fury-beast-ddr4-3200-mhz-32gb-2x16gb-cl16
ram(ram_c, ddr4, 32, 29995).
% KF556C36BBEK2-32 | https://www.pccomponentes.com/kingston-fury-beast-ddr5-5600mhz-32gb-2x16gb-cl36
ram(ram_d, ddr5, 32, 66900).
% CMK16GX4M2E3200C16 | PcComponentes | 01/12/2026
% https://www.pccomponentes.com/corsair-vengeance-lpx-ddr4-3200-pc4-25600-16gb-2x8gb-cl16-negro
ram(ram_e, ddr4, 16, 17199).
% TTCED432G3200HC16FDC01 | PcComponentes | 01/12/2026
% https://www.pccomponentes.com/team-group-t-create-expert-ddr4-3200mhz-pc4-25600-32gb-2x16gb-cl16
ram(ram_f, ddr4, 32, 24995).
% CT500BX500SSD1 | https://www.pccomponentes.com/disco-duro-crucial-bx500-500gb-disco-ssd-sata3-540mb-s
ssd(ssd_a, sata, 500, 13055).
% SNV3S/1000G | https://www.pccomponentes.com/disco-duro-kingston-nv3-1tb-disco-ssd-6000mb-s-nvme-pcie-4-0-m-2-gen4-2280-3d-nand
ssd(ssd_b, nvme, 1000, 14695).
% SNV3S/500G | PcComponentes | 01/12/2026
% https://www.pccomponentes.com/disco-duro-kingston-nv3-500gb-ssd-m-2-nvme-2280-pcie-4-0-3d-nand
ssd(ssd_c, nvme, 500, 9599).
% SNV3S/2000G | PcComponentes | 01/12/2026
% https://www.pccomponentes.com/disco-duro-kingston-nv3-2tb-ssd-m-2-nvme-2280-pcie-4-0-3d-nand
ssd(ssd_d, nvme, 2000, 27495).

% V550-009R | PcComponentes
% Precio: https://www.pccomponentes.com/tarjeta-grafica-msi-geforce-rtx-5060-ventus-2x-oc-8gb-gddr7-reflex-2-rtx-ai-dlss4-5
% Ficha: https://www.msi.com/Graphics-Card/GeForce-RTX-5060-8G-VENTUS-2X-OC/Specification
gpu(gpu_a, 8, 197, 550, pcie_8, 55864).
% 912-V532-029 | VIST-ES en PcComponentes
% Precio: https://www.pccomponentes.com/tarjeta-grafica-msi-geforce-rtx-5070-gaming-trio-oc-12gb-gddr7-reflex-2-rtx-ai-dlss4
% Ficha: https://www.msi.com/Graphics-Card/GeForce-RTX-5070-12G-GAMING-TRIO-OC/Specification
gpu(gpu_b, 12, 338, 650, pcie_16, 109690).
% 90YV0GB2-M0NA10 (DUAL-RTX3060-O12G-V2) | PcComponentes | 01/12/2026
% Precio: https://www.pccomponentes.com/asus-dual-geforce-rtx-3060-oc-edition-v2-12gb-gddr6
% Ficha: https://www.asus.com/es/motherboards-components/graphics-cards/dual/dual-rtx3060-o12g-v2/techspec/
gpu(gpu_c, 12, 200, 650, pcie_8, 45999).
% GeForce RTX 5070 12G VENTUS 2X OC | MORELE en PcComponentes | 01/12/2026
% Precio: https://www.pccomponentes.com/tarjeta-grafica-msi-geforce-rtx-5070-ventus-2x-oc-12gb-gddr7-reflex-2-rtx-ai-dlss4
% Ficha: https://www.msi.com/Graphics-Card/GeForce-RTX-5070-12G-VENTUS-2X-OC/Specification
gpu(gpu_d, 12, 236, 650, pcie_16, 99803).
% GV-N3050WF2OCV2-8GD G10 | PcComponentes | 01/12/2026
% Precio: https://www.pccomponentes.com/tarjeta-grafica-gigabyte-geforce-rtx-3050-windforce-oc-v2-8gb-gddr6-2-ventiladores
% Ficha: https://www.gigabyte.com/ie/Graphics-Card/GV-N3050WF2OCV2-8GD-rev-10/sp
% La longitud de 198,1 mm se redondea hacia arriba para comprobar el espacio.
gpu(gpu_e, 8, 199, 450, pcie_8, 37499).
% 11350-03-20G | PcComponentes | 01/12/2026
% Precio: https://www.pccomponentes.com/tarjeta-grafica-sapphire-pulse-amd-radeon-rx-9060-xt-16gb-gddr6-fsr-4
% Ficha: https://www.sapphiretech.com/es-es/consumer/pulse-radeon-rx-9060-xt-16g-gddr6
gpu(gpu_f, 16, 240, 450, pcie_8, 89125).
% GeForce RTX 5060 Ti 16G VENTUS 2X OC PLUS | PcComponentes | 01/12/2026
% Precio: https://www.pccomponentes.com/tarjeta-grafica-msi-geforce-rtx-5060-ti-ventus-2x-oc-plus-16gb-gddr7-reflex-2-rtx-ai-dlss4
% Ficha: https://es.msi.com/Graphics-Card/GeForce-RTX-5060-Ti-16G-VENTUS-2X-OC-PLUS/Specification
gpu(gpu_g, 16, 227, 600, pcie_8, 89999).
% 306-7ZP2A11-CE0 | PcComponentes
% Precio: https://www.pccomponentes.com/msi-mag-a550bn-550w-80-plus-bronze
% Ficha: https://www.msi.com/Power-Supply/MAG-A550BN/Specification
fuente(fuente_a, 550, atx, 140, 6095).
% CP-9020295-EU | PcComponentes
% Precio: https://www.pccomponentes.com/fuente-alimentacion-corsair-rme-series-rm750e-atx-3-1-pcie-5-1-750w-cybenetics-80-plus-gold-modular
% Ficha: https://www.corsair.com/es/es/p/psu/cp-9020295-eu/rme-series-rm750e-fully-modular-low-noise-atx-power-supply-eu-cp-9020295-eu
fuente(fuente_b, 750, atx, 140, 8490).
% 306-7G03R21-809 | 1foDiscount-es en PcComponentes
% Precio: https://www.pccomponentes.com/torre-pc-msi-mag-forge-100r-cristal-templado-usb-3-2-argb-negra
% Ficha: https://es.msi.com/PC-Case/MAG-FORGE-100R/Specification
caja(caja_a, 330, 160, 6098).
% CC-9011296-WW | PcComponentes
% Precio: https://www.pccomponentes.com/torre-pc-corsair-frame-4000d-rs-argb-semi-torre-e-atx-cristal-templado-usb-c-negra
% Ficha: https://www.corsair.com/es/es/p/pc-cases/cc-9011296-ww/frame-4000d-rs-argb-modular-mid-tower-pc-case-cc-9011296-ww
caja(caja_b, 430, 220, 8990).

% Nombres comerciales asociados a los identificadores internos.
nombre_componente(cpu_a, "AMD Ryzen 5 5600 Box").
nombre_componente(cpu_b, "AMD Ryzen 5 7600 Box").
nombre_componente(placa_a, "MSI B550-A PRO").
nombre_componente(placa_b, "Gigabyte B650 EAGLE").
nombre_componente(ram_a, "Kingston FURY Beast DDR4 3200 CL16, 2x8 GB").
nombre_componente(ram_b, "Kingston FURY Beast DDR5 5600 CL40, 2x8 GB").
nombre_componente(ram_c, "Kingston FURY Beast DDR4 3200 CL16, 2x16 GB").
nombre_componente(ram_d, "Kingston FURY Beast DDR5 5600 CL36, 2x16 GB").
nombre_componente(ram_e, "Corsair Vengeance LPX DDR4 3200 CL16, 2x8 GB").
nombre_componente(ram_f, "Team Group T-Create Expert DDR4 3200 CL16, 2x16 GB").
nombre_componente(ssd_a, "Crucial BX500 500 GB SATA").
nombre_componente(ssd_b, "Kingston NV3 1 TB NVMe").
nombre_componente(ssd_c, "Kingston NV3 500 GB NVMe").
nombre_componente(ssd_d, "Kingston NV3 2 TB NVMe").
nombre_componente(gpu_a, "MSI GeForce RTX 5060 VENTUS 2X OC").
nombre_componente(gpu_b, "MSI GeForce RTX 5070 GAMING TRIO OC").
nombre_componente(gpu_c, "ASUS Dual GeForce RTX 3060 OC V2").
nombre_componente(gpu_d, "MSI GeForce RTX 5070 VENTUS 2X OC").
nombre_componente(gpu_e, "Gigabyte GeForce RTX 3050 WINDFORCE OC V2").
nombre_componente(gpu_f, "Sapphire PULSE Radeon RX 9060 XT").
nombre_componente(gpu_g, "MSI GeForce RTX 5060 Ti VENTUS 2X OC PLUS").
nombre_componente(fuente_a, "MSI MAG A550BN 550 W").
nombre_componente(fuente_b, "Corsair RM750e 750 W").
nombre_componente(caja_a, "MSI MAG FORGE 100R").
nombre_componente(caja_b, "Corsair FRAME 4000D RS ARGB").

% Interfaces admitidas por cada placa para los SSD del catalogo.
placa_admite_ssd(placa_a, sata).
placa_admite_ssd(placa_a, nvme).
placa_admite_ssd(placa_b, sata).
placa_admite_ssd(placa_b, nvme).

% Formatos de placa y fuente admitidos por las cajas.
formato_placa(placa_a, atx).
formato_placa(placa_b, atx).
caja_admite_placa(caja_a, atx).
caja_admite_placa(caja_a, micro_atx).
caja_admite_placa(caja_a, mini_itx).
caja_admite_placa(caja_b, atx).
caja_admite_placa(caja_b, micro_atx).
caja_admite_placa(caja_b, mini_itx).
caja_admite_fuente(caja_a, atx).
caja_admite_fuente(caja_b, atx).

% Conectores GPU incluidos con cada fuente. Se modela el uso sin adaptadores.
fuente_incluye_conector(fuente_a, pcie_8).
fuente_incluye_conector(fuente_b, pcie_8).
fuente_incluye_conector(fuente_b, pcie_16).

% El presupuesto directo de Clingo se puede indicar en euros enteros
% (-c presupuesto=1400) o, para importes exactos, en centimos.
#const presupuesto = 1400.
#const presupuesto_centimos = presupuesto * 100.
#const ram_minima_gb = 0.
#const ram_preferida_gb = 0.
#const ssd_minimo_gb = 0.
#const ssd_preferido_gb = 0.
#const vram_minima_gb = 0.

% Elegir exactamente una pieza de cada uno de los siete tipos.
1 { elegir_cpu(C) : cpu(C, _, _) } 1.
1 { elegir_placa(P) : placa(P, _, _, _) } 1.
1 { elegir_ram(R) : ram(R, _, _, _) } 1.
1 { elegir_ssd(D) : ssd(D, _, _, _) } 1.
1 { elegir_gpu(G) : gpu(G, _, _, _, _, _) } 1.
1 { elegir_fuente(F) : fuente(F, _, _, _, _) } 1.
1 { elegir_caja(K) : caja(K, _, _, _) } 1.

% Prohibir las parejas con sockets distintos.
:- elegir_cpu(C), elegir_placa(P),
   cpu(C, SocketCPU, _), placa(P, SocketPlaca, _, _),
   SocketCPU != SocketPlaca.

% La RAM debe ser del tipo admitido por la placa.
:- elegir_placa(P), elegir_ram(R),
   placa(P, _, TipoAdmitido, _), ram(R, TipoRAM, _, _),
   TipoAdmitido != TipoRAM.

% La placa debe admitir la interfaz del SSD elegido.
:- elegir_placa(P), elegir_ssd(D), ssd(D, Interfaz, _, _),
   not placa_admite_ssd(P, Interfaz).

% La RAM elegida debe alcanzar el minimo solicitado.
capacidad_ram(Gb) :- elegir_ram(R), ram(R, _, Gb, _).
:- capacidad_ram(Gb), Gb < ram_minima_gb.

% El SSD elegido debe alcanzar el minimo de almacenamiento solicitado.
capacidad_ssd(Gb) :- elegir_ssd(D), ssd(D, _, Gb, _).
:- capacidad_ssd(Gb), Gb < ssd_minimo_gb.

% La grafica elegida debe alcanzar la VRAM minima solicitada.
capacidad_vram(Gb) :- elegir_gpu(G), gpu(G, Gb, _, _, _, _).
:- capacidad_vram(Gb), Gb < vram_minima_gb.

% La grafica debe caber en la caja y recibir alimentacion adecuada.
:- elegir_gpu(G), elegir_caja(K), gpu(G, _, Longitud, _, _, _),
   caja(K, MaxGpu, _, _), Longitud > MaxGpu.
:- elegir_gpu(G), elegir_fuente(F), gpu(G, _, _, PotenciaRecomendada, _, _),
   fuente(F, Potencia, _, _, _), Potencia < PotenciaRecomendada.
:- elegir_gpu(G), elegir_fuente(F), gpu(G, _, _, _, Conector, _),
   not fuente_incluye_conector(F, Conector).

% La caja debe admitir el formato de la placa y el formato y longitud de la fuente.
:- elegir_placa(P), elegir_caja(K), formato_placa(P, Formato),
   not caja_admite_placa(K, Formato).
:- elegir_fuente(F), elegir_caja(K), fuente(F, _, Formato, _, _),
   not caja_admite_fuente(K, Formato).
:- elegir_fuente(F), elegir_caja(K), fuente(F, _, _, Longitud, _),
   caja(K, _, MaxFuente, _), Longitud > MaxFuente.

% Obtener los precios de las piezas elegidas y calcular el total.
precio_cpu(Precio) :- elegir_cpu(C), cpu(C, _, Precio).
precio_placa(Precio) :- elegir_placa(P), placa(P, _, _, Precio).
precio_ram(Precio) :- elegir_ram(R), ram(R, _, _, Precio).
precio_ssd(Precio) :- elegir_ssd(D), ssd(D, _, _, Precio).
precio_gpu(Precio) :- elegir_gpu(G), gpu(G, _, _, _, _, Precio).
precio_fuente(Precio) :- elegir_fuente(F), fuente(F, _, _, _, Precio).
precio_caja(Precio) :- elegir_caja(K), caja(K, _, _, Precio).
total(T) :-
    precio_cpu(PrecioCPU), precio_placa(PrecioPlaca),
    precio_ram(PrecioRAM), precio_ssd(PrecioSSD),
    precio_gpu(PrecioGPU), precio_fuente(PrecioFuente), precio_caja(PrecioCaja),
    T = PrecioCPU + PrecioPlaca + PrecioRAM + PrecioSSD + PrecioGPU + PrecioFuente + PrecioCaja.

% Prohibir las configuraciones que superen el presupuesto.
:- total(T), T > presupuesto_centimos.

% RAM y SSD tienen el mismo peso. Si se incumplen las mismas preferencias
% en numero, decide el menor precio.
#minimize { 1@2, ram : capacidad_ram(Gb), Gb < ram_preferida_gb;
            1@2, ssd : capacidad_ssd(Gb), Gb < ssd_preferido_gb }.
#minimize { T@1 : total(T) }.

% Obtener los nombres de los componentes elegidos.
nombre_cpu(Nombre) :- elegir_cpu(Id), nombre_componente(Id, Nombre).
nombre_placa(Nombre) :- elegir_placa(Id), nombre_componente(Id, Nombre).
nombre_ram(Nombre) :- elegir_ram(Id), nombre_componente(Id, Nombre).
nombre_ssd(Nombre) :- elegir_ssd(Id), nombre_componente(Id, Nombre).
nombre_gpu(Nombre) :- elegir_gpu(Id), nombre_componente(Id, Nombre).
nombre_fuente(Nombre) :- elegir_fuente(Id), nombre_componente(Id, Nombre).
nombre_caja(Nombre) :- elegir_caja(Id), nombre_componente(Id, Nombre).

% Mostrar las piezas elegidas, sus nombres y precios, y el total.
#show elegir_cpu/1.
#show elegir_placa/1.
#show elegir_ram/1.
#show elegir_ssd/1.
#show elegir_gpu/1.
#show elegir_fuente/1.
#show elegir_caja/1.
#show nombre_cpu/1.
#show nombre_placa/1.
#show nombre_ram/1.
#show nombre_ssd/1.
#show nombre_gpu/1.
#show nombre_fuente/1.
#show nombre_caja/1.
#show precio_cpu/1.
#show precio_placa/1.
#show precio_ram/1.
#show precio_ssd/1.
#show precio_gpu/1.
#show precio_fuente/1.
#show precio_caja/1.
#show capacidad_ram/1.
#show capacidad_ssd/1.
#show capacidad_vram/1.
#show total/1.
