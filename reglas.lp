% =============================================================================
% Reglas del configurador de PC (versión 4)
%
% Se combina con catalogo.lp (las piezas) y con los hechos de la petición, que
% añade consultar_pc.py:
%   presupuesto(C)                 presupuesto máximo en céntimos
%   ram_min(G), ram_pref(G)        RAM mínima y preferida, en GB
%   ssd_min(G), ssd_pref(G)        almacenamiento mínimo y preferido, en GB
%   vram_min(G), vram_pref(G)      memoria de la gráfica mínima y preferida, en GB
%   uso(U)                         juegos, edicion u ofimatica
%   marca_cpu_pref(M), marca_gpu_pref(M)
% Cualquiera de estos hechos puede faltar.
% =============================================================================

% -----------------------------------------------------------------------------
% 1. Conocimiento sobre los usos
% -----------------------------------------------------------------------------
% Requisitos mínimos que impone cada uso.
uso_requisito(juegos, ram, 16).   uso_requisito(juegos, vram, 8).
uso_requisito(edicion, ram, 32).  uso_requisito(edicion, vram, 8).
uso_requisito(ofimatica, ram, 8).

% Usos que exigen una gráfica dedicada.
uso_grafica_dedicada(juegos).
uso_grafica_dedicada(edicion).

% Importancia de la CPU y de la gráfica en el rendimiento de cada uso.
peso(juegos, cpu, 1).     peso(juegos, grafica, 3).
peso(edicion, cpu, 2).    peso(edicion, grafica, 1).
peso(ofimatica, cpu, 0).  peso(ofimatica, grafica, 0).
peso(ninguno, cpu, 1).    peso(ninguno, grafica, 1).

hay_uso :- uso(_).
uso_efectivo(U) :- uso(U).
uso_efectivo(ninguno) :- not hay_uso.

% Requisitos finales: el mayor entre lo que pide el usuario y lo que exige el uso.
req(ram, R)  :- R = #max { 0; G : ram_min(G);  G : uso_efectivo(U), uso_requisito(U, ram, G) }.
req(ssd, R)  :- R = #max { 0; G : ssd_min(G) }.
req(vram, R) :- R = #max { 0; G : vram_min(G); G : uso_efectivo(U), uso_requisito(U, vram, G) }.

necesita_grafica_dedicada :- uso_efectivo(U), uso_grafica_dedicada(U).
necesita_grafica_dedicada :- req(vram, V), V > 0.

% -----------------------------------------------------------------------------
% 2. Elección de piezas
% -----------------------------------------------------------------------------
1 { sel(X) : cpu(X) } 1.
1 { sel(X) : placa(X) } 1.
1 { sel(X) : ram(X) } 1.
1 { sel(X) : ssd(X) } 1.
1 { sel(X) : fuente(X) } 1.
1 { sel(X) : caja(X) } 1.
{ sel(X) : gpu(X) } 1.                                 % la gráfica dedicada es opcional

tiene_grafica :- sel(X), gpu(X).

% Sin gráfica dedicada, la CPU debe tener gráficos integrados y el uso no debe exigirla.
:- not tiene_grafica, necesita_grafica_dedicada.
:- not tiene_grafica, sel(C), cpu(C), not cpu_igpu(C).

% -----------------------------------------------------------------------------
% 3. Compatibilidad
% -----------------------------------------------------------------------------
:- sel(C), cpu(C), sel(P), placa(P), cpu_socket(C, S), not placa_socket(P, S).
:- sel(P), placa(P), sel(R), ram(R), ram_tipo(R, T), not placa_ram(P, T).
:- sel(P), placa(P), sel(D), ssd(D), ssd_interfaz(D, I), not placa_ssd(P, I).
:- sel(P), placa(P), sel(K), caja(K), placa_formato(P, F), not caja_placa(K, F).
:- sel(F), fuente(F), sel(K), caja(K), fuente_formato(F, T), not caja_fuente(K, T).
:- sel(F), fuente(F), sel(K), caja(K), fuente_longitud(F, L), caja_max_fuente(K, M), L > M.
:- sel(G), gpu(G), sel(K), caja(K), gpu_longitud(G, L), caja_max_gpu(K, M), L > M.
:- sel(G), gpu(G), sel(F), fuente(F), gpu_fuente_w(G, W), fuente_w(F, P), P < W.
:- sel(G), gpu(G), sel(F), fuente(F), gpu_conector(G, C), not fuente_conector(F, C).

% -----------------------------------------------------------------------------
% 4. Requisitos de capacidad y presupuesto
% -----------------------------------------------------------------------------
capacidad(ram, G)  :- sel(R), ram(R), ram_gb(R, G).
capacidad(ssd, G)  :- sel(D), ssd(D), ssd_gb(D, G).
capacidad(vram, G) :- sel(X), gpu(X), gpu_vram(X, G).
capacidad(vram, 0) :- not tiene_grafica.

:- capacidad(K, G), req(K, M), G < M.

% La suma se calcula dentro de la restricción, sin crear un átomo por cada total posible.
:- presupuesto(B), #sum { P, X : sel(X), precio(X, P) } > B.

% -----------------------------------------------------------------------------
% 5. Objetivo, por orden de prioridad
% -----------------------------------------------------------------------------
% Prioridad 3: cumplir el mayor número de preferencias.
pref_incumplida(ram)  :- ram_pref(P),  capacidad(ram, G),  G < P.
pref_incumplida(ssd)  :- ssd_pref(P),  capacidad(ssd, G),  G < P.
pref_incumplida(vram) :- vram_pref(P), capacidad(vram, G), G < P.
pref_incumplida(marca_cpu) :- marca_cpu_pref(M), sel(C), cpu(C), not cpu_marca(C, M).
grafica_de_marca(M) :- sel(X), gpu(X), gpu_marca(X, M).
pref_incumplida(marca_gpu) :- marca_gpu_pref(M), not grafica_de_marca(M).
#minimize { 1@3, K : pref_incumplida(K) }.

% Prioridad 2: maximizar el rendimiento, ponderado según el uso.
puntos(cpu, P)     :- sel(C), cpu(C), cpu_puntos(C, P).
puntos(grafica, P) :- sel(X), gpu(X), gpu_puntos(X, P).
puntos(grafica, P) :- not tiene_grafica, sel(C), cpu(C), cpu_igpu_puntos(C, P).
#maximize { W * P@2, K : puntos(K, P), uso_efectivo(U), peso(U, K, W) }.

% Prioridad 1: a igualdad de lo anterior, el precio más bajo.
#minimize { P@1, X : sel(X), precio(X, P) }.

% -----------------------------------------------------------------------------
% 6. Salida
% -----------------------------------------------------------------------------
elegida(cpu, X)     :- sel(X), cpu(X).
elegida(placa, X)   :- sel(X), placa(X).
elegida(ram, X)     :- sel(X), ram(X).
elegida(ssd, X)     :- sel(X), ssd(X).
elegida(grafica, X) :- sel(X), gpu(X).
elegida(fuente, X)  :- sel(X), fuente(X).
elegida(caja, X)    :- sel(X), caja(X).

#show elegida/2.
#show puntos/2.
#show capacidad/2.
#show req/2.
#show pref_incumplida/1.
#show tiene_grafica/0.
#show uso_efectivo/1.
