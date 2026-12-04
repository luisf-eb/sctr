"""Interface CLI e console interativo de bancada do simulador M2/M3."""

from __future__ import annotations

import argparse
import json
import sys
import time

from m6_simulator import __version__
from m6_simulator.config import ConfigSimulador, carregar_configuracao
from m6_simulator.network import ClienteUDP, EventoEstadoRecebido
from m6_simulator.protocol import gerar_corpus_malformado
from m6_simulator.report import (
    calcular_estatisticas,
    imprimir_resumo_console,
    salvar_evidencias,
)
from m6_simulator.suites import SUITES_DISPONIVEIS


def _imprimir_cabecalho(cfg: ConfigSimulador) -> None:
    destino, porta_tx = cfg.rede.endereco_envio
    modo_tx = "BROADCAST" if cfg.rede.usar_broadcast_tx else "UNICAST"
    print(f"M6 Simulator v{__version__} | Config: {cfg.arquivo_origem.name}")
    print(
        f"  TX UDP ({modo_tx}): {destino}:{porta_tx} | "
        f"RX UDP: {cfg.rede.ip_escuta}:{cfg.rede.porta_rx}"
    )
    print(
        f"  Dispositivo: idMU={cfg.dispositivo.id_mu} | idChave={cfg.dispositivo.id_chave} | "
        f"tipo_trip={cfg.protocolo.tipo_trip}"
    )


def _cmd_config(cfg: ConfigSimulador) -> int:
    print(json.dumps(cfg.para_dict(), ensure_ascii=False, indent=2))
    return 0


def _cmd_acao_manual(cfg: ConfigSimulador, acao: str) -> int:
    acao_norm = acao.upper()
    with ClienteUDP(cfg) as cliente:
        res = cliente.enviar_cmd_chave_com_reenvio(acao_norm)
    if res.sucesso and res.estado_recebido is not None:
        est = res.estado_recebido
        rtt = f"{res.rtt_udp_est_chave_ms:.3f} ms" if res.rtt_udp_est_chave_ms is not None else "-"
        print(
            f"[OK] CMD_CHAVE ({acao_norm}) idReq={res.id_requisicao} -> "
            f"estado={est.estado}, bloqueadaTrip={est.bloqueada_trip}, "
            f"tentativas={res.tentativas}, RTT UDP={rtt}"
        )
        return 0
    print(f"[FALHA] CMD_CHAVE ({acao_norm}) idReq={res.id_requisicao}: {res.motivo_falha}")
    return 1


def _cmd_acao_trip(cfg: ConfigSimulador, estado_trip: str) -> int:
    estado_norm = estado_trip.upper()
    with ClienteUDP(cfg) as cliente:
        res = cliente.enviar_rajada_trip(estado_norm)
    intervalos = ", ".join(f"{x:.3f}" for x in res.intervalos_reais_ms) or "pacote único"
    if res.sucesso and res.estado_recebido is not None:
        est = res.estado_recebido
        rtt = f"{res.rtt_udp_est_chave_ms:.3f} ms" if res.rtt_udp_est_chave_ms is not None else "-"
        print(
            f"[OK] TRIP ({estado_norm}) idEvento={res.id_evento} ({res.pacotes_enviados}x) -> "
            f"estado={est.estado}, bloqueadaTrip={est.bloqueada_trip}, "
            f"RTT UDP={rtt}, intervalos_ms=[{intervalos}]"
        )
        return 0
    print(
        f"[FALHA] TRIP ({estado_norm}) idEvento={res.id_evento} ({res.pacotes_enviados}x): "
        f"{res.motivo_falha} | intervalos_ms=[{intervalos}]"
    )
    return 1


def _cmd_monitor(cfg: ConfigSimulador) -> int:
    print("Escutando EST_CHAVE (103/1) continuamente... Pressione Ctrl+C para encerrar.\n")
    min_ok = cfg.temporizacao.heartbeat_nominal_ms - cfg.temporizacao.heartbeat_tolerancia_ms
    max_ok = cfg.temporizacao.heartbeat_nominal_ms + cfg.temporizacao.heartbeat_tolerancia_ms

    def _ao_receber(ev: EventoEstadoRecebido) -> None:
        p = ev.pacote
        delta_txt = "-"
        alerta = ""
        if ev.delta_batimento_ms is not None:
            delta_txt = f"{ev.delta_batimento_ms:.2f} ms"
            if not (min_ok <= ev.delta_batimento_ms <= max_ok):
                alerta = " [FORA DA FAIXA]"
        print(
            f"[{p.recebido_iso}] {ev.classificacao:<11} | {p.id_chave} | "
            f"estado={p.estado:<7} | bloq={str(p.bloqueada_trip):<5} | "
            f"idReq={p.id_requisicao:<4} | delta={delta_txt}{alerta} | origem={p.ip_origem}"
        )

    with ClienteUDP(cfg) as cliente:
        cliente.registrar_callback(_ao_receber)
        try:
            while True:
                time.sleep(0.25)
        except KeyboardInterrupt:
            pass

        est_hb = calcular_estatisticas(cliente.estatisticas.deltas_batimento_ms)
        print("\n--- Resumo do Monitoramento ---")
        print(
            f"Válidos={cliente.estatisticas.pacotes_validos} | "
            f"Batimentos={cliente.estatisticas.batimentos} | "
            f"Outra chave={cliente.estatisticas.pacotes_outra_chave} | "
            f"Inválidos={cliente.estatisticas.pacotes_invalidos}"
        )
        if est_hb.n > 0:
            print(
                f"Batimento (n={est_hb.n}): min={est_hb.minimo:.2f} ms | "
                f"med={est_hb.mediana:.2f} ms | p95={est_hb.p95:.2f} ms | "
                f"MAX={est_hb.maximo:.2f} ms"
            )
    return 0


def _cmd_interativo(cfg: ConfigSimulador) -> int:
    mostrar_batimentos = False
    ultimo_resumo_estado: tuple[str, bool | None] | None = None

    def _imprimir_ajuda() -> None:
        print(
            "\nComandos disponíveis na bancada:\n"
            "  fechar (f)      -> envia CMD_CHAVE (FECHAR) com reenvio M3\n"
            "  abrir  (a)      -> envia CMD_CHAVE (ABRIR) com reenvio M3\n"
            "  trip   (t)      -> dispara rajada TRIP (INICIO) do M2\n"
            "  fim             -> envia TRIP (FIM) correlacionado ao idEvento ativo\n"
            "  malformado (m)  -> envia lote rápido de 10 pacotes malformados/estrangeiros\n"
            "  hb              -> alterna exibição ao vivo de cada batimento (1 s)\n"
            "  status (s)      -> exibe último estado conhecido e estatísticas da sessão\n"
            "  ajuda  (h)      -> exibe esta ajuda\n"
            "  sair   (q)      -> encerra o modo interativo\n"
        )

    def _ao_receber(ev: EventoEstadoRecebido) -> None:
        nonlocal ultimo_resumo_estado
        p = ev.pacote
        assinatura = (p.estado, p.bloqueada_trip)
        mudou = assinatura != ultimo_resumo_estado
        ultimo_resumo_estado = assinatura

        if ev.classificacao == "CONFIRMACAO":
            return
        if mudou or mostrar_batimentos:
            delta_txt = f" delta={ev.delta_batimento_ms:.1f}ms" if ev.delta_batimento_ms else ""
            tag = "MUDANCA" if mudou else "BATIMENTO"
            print(
                f"\n[RX {tag}] {p.id_chave} estado={p.estado} "
                f"bloqueadaTrip={p.bloqueada_trip} idReq={p.id_requisicao}{delta_txt}"
            )
            print("sim> ", end="", flush=True)

    _imprimir_ajuda()
    with ClienteUDP(cfg) as cliente:
        cliente.registrar_callback(_ao_receber)
        while True:
            try:
                linha = input("sim> ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if not linha:
                continue
            if linha in ("sair", "q", "exit"):
                break
            if linha in ("ajuda", "h", "help"):
                _imprimir_ajuda()
            elif linha in ("fechar", "f"):
                res = cliente.enviar_cmd_chave_com_reenvio("FECHAR")
                if res.sucesso and res.estado_recebido is not None:
                    est = res.estado_recebido
                    print(
                        f"  [ACK] estado={est.estado} bloqueadaTrip={est.bloqueada_trip} "
                        f"idReq={res.id_requisicao} tent={res.tentativas} "
                        f"RTT={res.rtt_udp_est_chave_ms:.3f} ms"
                    )
                else:
                    print(f"  [FALHA] {res.motivo_falha}")
            elif linha in ("abrir", "a"):
                res = cliente.enviar_cmd_chave_com_reenvio("ABRIR")
                if res.sucesso and res.estado_recebido is not None:
                    est = res.estado_recebido
                    print(
                        f"  [ACK] estado={est.estado} bloqueadaTrip={est.bloqueada_trip} "
                        f"idReq={res.id_requisicao} tent={res.tentativas} "
                        f"RTT={res.rtt_udp_est_chave_ms:.3f} ms"
                    )
                else:
                    print(f"  [FALHA] {res.motivo_falha}")
            elif linha in ("trip", "t"):
                res_t = cliente.enviar_rajada_trip("INICIO")
                if res_t.sucesso and res_t.estado_recebido is not None:
                    est = res_t.estado_recebido
                    max_int = max(res_t.intervalos_reais_ms) if res_t.intervalos_reais_ms else 0.0
                    print(
                        f"  [TRIP INICIO] idEv={res_t.id_evento} ({res_t.pacotes_enviados}x) -> "
                        f"estado={est.estado} bloqueadaTrip={est.bloqueada_trip} "
                        f"RTT={res_t.rtt_udp_est_chave_ms:.3f} ms max_dt_rajada={max_int:.3f} ms"
                    )
                else:
                    print(f"  [FALHA TRIP] {res_t.motivo_falha}")
            elif linha == "fim":
                res_f = cliente.enviar_rajada_trip("FIM")
                if res_f.sucesso and res_f.estado_recebido is not None:
                    est = res_f.estado_recebido
                    print(
                        f"  [TRIP FIM] idEv={res_f.id_evento} -> estado={est.estado} "
                        f"bloqueadaTrip={est.bloqueada_trip} "
                        f"RTT={res_f.rtt_udp_est_chave_ms:.3f} ms"
                    )
                else:
                    print(f"  [FALHA TRIP FIM] {res_f.motivo_falha}")
            elif linha in ("malformado", "m"):
                lote = gerar_corpus_malformado(
                    10,
                    id_mu_local=cfg.dispositivo.id_mu,
                    id_chave_local=cfg.dispositivo.id_chave,
                    id_mu_estranho=cfg.dispositivo.id_mu_estranho,
                    id_chave_estranho=cfg.dispositivo.id_chave_estranho,
                    tipo_trip=cfg.protocolo.tipo_trip,
                )
                for _, payload in lote:
                    cliente.enviar_bytes_brutos(payload)
                    time.sleep(0.005)
                print("  [OK] Lote de 10 pacotes malformados/estrangeiros enviado.")
            elif linha == "hb":
                mostrar_batimentos = not mostrar_batimentos
                estado_txt = "ATIVADA" if mostrar_batimentos else "DESATIVADA"
                print(f"  Exibição contínua de batimentos: {estado_txt}")
            elif linha in ("status", "s"):
                e = cliente.estatisticas
                hb = calcular_estatisticas(e.deltas_batimento_ms)
                ult = (
                    f"estado={e.ultimo_estado.estado}, bloq={e.ultimo_estado.bloqueada_trip}, "
                    f"idReq={e.ultimo_estado.id_requisicao}"
                    if e.ultimo_estado is not None
                    else "nenhum pacote recebido ainda"
                )
                print(f"  Último estado: {ult}")
                print(
                    f"  Pacotes: válidos={e.pacotes_validos} (ACK={e.confirmacoes}, "
                    f"HB={e.batimentos}) | outra_chave={e.pacotes_outra_chave} | "
                    f"inválidos={e.pacotes_invalidos}"
                )
                if hb.n > 0:
                    print(
                        f"  Batimento silencioso (n={hb.n}): min={hb.minimo:.2f} ms | "
                        f"med={hb.mediana:.2f} ms | MAX={hb.maximo:.2f} ms"
                    )
            else:
                print(f"  Comando desconhecido: '{linha}'. Digite 'ajuda' para listar opções.")
    return 0


def _cmd_suite(cfg: ConfigSimulador, nome_suite: str) -> int:
    executor = SUITES_DISPONIVEIS[nome_suite]
    with ClienteUDP(cfg) as cliente:
        resultado = executor(cliente)
    pasta = salvar_evidencias(resultado, cfg)
    imprimir_resumo_console(resultado, pasta)
    return 0 if resultado.aprovado else 1


def construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sim",
        description=(
            "Simulador UDP dos Módulos 2 (Proteção) e 3 (IHM) para o Módulo 6 (SCTR/UFU). "
            "Os parâmetros de rede, dispositivo e ensaios são lidos de 'config.local.json' "
            "(ou 'config.example.json')."
        ),
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    sub.add_parser("config", help="Exibe a configuração ativa carregada do arquivo JSON.")
    sub.add_parser("monitor", help="Escuta passivamente EST_CHAVE na porta UDP 5002.")
    sub.add_parser("interactive", help="Abre console interativo de bancada (M2/M3 ao vivo).")

    p_cmd = sub.add_parser("cmd", help="Envia uma Manobra Manual (CMD_CHAVE) do Módulo 3.")
    p_cmd.add_argument("acao", choices=["abrir", "fechar"], help="Ação da chave.")

    p_trip = sub.add_parser("trip", help="Envia um Disparo de Proteção (TRIP) do Módulo 2.")
    p_trip.add_argument("estado", choices=["inicio", "fim"], help="Borda do evento TRIP.")

    descricoes_suites = {
        "t01": "T-01: Inicialização segura (fail-safe) e periodicidade inicial (guiado).",
        "t02": "T-02: 20 ciclos alternados FECHAR/ABRIR + 10 reenvios idempotentes.",
        "t03": "T-03: Rajadas de TRIP (INICIO) a 1 ms em FECHADA e ABERTA.",
        "t04": "T-04: Intertravamento (lockout), TRIP (FIM) e religamento manual.",
        "t05": "T-05: Reset local de bloqueio via botão físico ou serial (guiado).",
        "t06": "T-06: Robustez a 1.000 pacotes malformados e MU-02/CH-02.",
        "t07": "T-07: Perda e reconexão de Wi-Fi mantendo estado físico (guiado).",
        "t08": "T-08: 1.000 ciclos completos (T04->T09->T12) + 10 min de supervisão.",
        "t09": "T-09: 50 disparos TRIP com timestamps para validação no osciloscópio.",
    }
    for codigo, ajuda in descricoes_suites.items():
        sub.add_parser(codigo, help=ajuda)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = construir_parser()
    args = parser.parse_args(argv)

    try:
        cfg = carregar_configuracao()
    except (FileNotFoundError, ValueError, KeyError) as exc:
        print(f"Erro ao carregar configuração: {exc}", file=sys.stderr)
        return 2

    if args.comando == "config":
        return _cmd_config(cfg)

    _imprimir_cabecalho(cfg)

    try:
        if args.comando == "monitor":
            return _cmd_monitor(cfg)
        if args.comando == "interactive":
            return _cmd_interativo(cfg)
        if args.comando == "cmd":
            return _cmd_acao_manual(cfg, args.acao)
        if args.comando == "trip":
            return _cmd_acao_trip(cfg, args.estado)
        if args.comando in SUITES_DISPONIVEIS:
            return _cmd_suite(cfg, args.comando)
    except OSError as exc:
        print(f"Erro de rede UDP: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
