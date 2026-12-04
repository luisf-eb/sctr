"""Suítes de validação T-01 a T-09 do Módulo 6 (fiel à Tabela de Testes do TR-06)."""

from __future__ import annotations

import threading
import time
from collections import Counter

from m6_simulator.network import (
    ClienteUDP,
    EventoEstadoRecebido,
    agora_iso,
    esperar_preciso_ns,
)
from m6_simulator.protocol import EstadoChaveRecebido, gerar_corpus_malformado
from m6_simulator.report import (
    AmostraEvento,
    CriterioVerificacao,
    ResultadoEnsaio,
    calcular_estatisticas,
)


def _fmt_ms(valor: float | None) -> str:
    return "" if valor is None else f"{valor:.4f}"


def _fmt_bool(valor: bool | None) -> str:
    return "" if valor is None else ("true" if valor else "false")


def _aguardar_enter(mensagem: str) -> None:
    input(f"\n[BANCADA] {mensagem} (pressione ENTER para continuar) ")


def _preparar_aberta_desbloqueada(cliente: ClienteUDP) -> tuple[bool, str]:
    """Garante o atuador no estado operacional ABERTA (sem intertravamento)."""
    ultimo = cliente.estatisticas.ultimo_estado
    if ultimo is not None and ultimo.bloqueada_trip is True:
        res_fim = cliente.enviar_rajada_trip("FIM")
        if not res_fim.sucesso:
            return False, f"Falha ao liberar bloqueio inicial: {res_fim.motivo_falha}"

    res_abrir = cliente.enviar_cmd_chave_com_reenvio("ABRIR")
    if not res_abrir.sucesso or res_abrir.estado_recebido is None:
        return False, f"Falha ao posicionar chave em ABERTA: {res_abrir.motivo_falha}"

    if res_abrir.estado_recebido.bloqueada_trip is True:
        res_fim = cliente.enviar_rajada_trip("FIM")
        if not res_fim.sucesso:
            return False, f"Chave permaneceu bloqueada após TRIP (FIM): {res_fim.motivo_falha}"
        res_abrir = cliente.enviar_cmd_chave_com_reenvio("ABRIR")
        if not res_abrir.sucesso or res_abrir.estado_recebido is None:
            return False, f"Falha ao confirmar ABERTA após desbloqueio: {res_abrir.motivo_falha}"

    ok = (
        res_abrir.estado_recebido.estado == "ABERTA"
        and res_abrir.estado_recebido.bloqueada_trip is not True
    )
    return ok, "OK" if ok else f"Estado inicial inesperado: {res_abrir.estado_recebido}"


def _criterio_batimento(
    deltas: list[float],
    *,
    nominal_ms: float,
    tolerancia_ms: float,
) -> CriterioVerificacao:
    min_ok = nominal_ms - tolerancia_ms
    max_ok = nominal_ms + tolerancia_ms
    est = calcular_estatisticas(deltas)
    if est.n == 0 or est.minimo is None or est.maximo is None:
        return CriterioVerificacao(
            nome="Periodicidade do Batimento (EST_CHAVE)",
            esperado=f"{nominal_ms:.0f} ± {tolerancia_ms:.0f} ms (N >= 1)",
            observado="0 intervalos silenciosos coletados",
            aprovado=False,
        )
    aprovado = est.minimo >= min_ok and est.maximo <= max_ok
    return CriterioVerificacao(
        nome="Periodicidade do Batimento (EST_CHAVE)",
        esperado=f"[{min_ok:.0f}, {max_ok:.0f}] ms em 100% dos intervalos",
        observado=f"n={est.n}, min={est.minimo:.2f} ms, max={est.maximo:.2f} ms",
        aprovado=aprovado,
    )


def executar_t01(cliente: ClienteUDP) -> ResultadoEnsaio:
    """T-01: Inicialização segura (fail-safe) e periodicidade inicial."""
    cfg = cliente.config
    inicio = agora_iso()
    amostras: list[AmostraEvento] = []
    resets_ok = 0

    print("\n=== T-01: Inicialização segura (fail-safe) e periodicidade inicial ===")
    print(
        f"Serão validados {cfg.ensaios.t01_resets} resets do ESP32 seguidos de "
        f"{cfg.ensaios.t01_duracao_heartbeat_s:.0f} s de monitoramento de batimento."
    )

    for indice in range(1, cfg.ensaios.t01_resets + 1):
        _aguardar_enter(
            f"Reset {indice}/{cfg.ensaios.t01_resets}: energize ou pressione RESET no ESP32 "
            "observando PIN_RELE = LOW no osciloscópio"
        )
        print("  Aguardando primeiro EST_CHAVE após boot (até 20 s)...")
        est = cliente.aguardar_estado(lambda _: True, timeout_s=20.0)
        if est is None:
            print("  [FALHA] Nenhum pacote EST_CHAVE recebido em 20 s.")
            amostras.append(
                AmostraEvento(
                    timestamp_iso=agora_iso(),
                    ensaio="T-01",
                    categoria="RESET_BOOT",
                    enviado=f"reset_{indice}",
                    resultado="FAIL",
                    observacao="Timeout aguardando EST_CHAVE pós-boot",
                )
            )
            continue

        ok_reset = est.estado == "ABERTA" and est.bloqueada_trip is not True
        if ok_reset:
            resets_ok += 1
        status_txt = "OK" if ok_reset else "FAIL"
        print(
            f"  [{status_txt}] Recebido EST_CHAVE: estado={est.estado}, "
            f"bloqueadaTrip={est.bloqueada_trip}, idReq={est.id_requisicao}"
        )
        amostras.append(
            AmostraEvento(
                timestamp_iso=est.recebido_iso,
                ensaio="T-01",
                categoria="RESET_BOOT",
                enviado=f"reset_{indice}",
                id_correlacao=str(est.id_requisicao),
                estado_recebido=est.estado,
                bloqueada_trip=_fmt_bool(est.bloqueada_trip),
                resultado="PASS" if ok_reset else "FAIL",
            )
        )

    print(
        f"\nMonitorando batimentos silenciosos por {cfg.ensaios.t01_duracao_heartbeat_s:.0f} s..."
    )
    eventos_hb = cliente.coletar_batimentos(cfg.ensaios.t01_duracao_heartbeat_s)
    deltas_hb: list[float] = []
    for ev in eventos_hb:
        if ev.delta_batimento_ms is not None:
            deltas_hb.append(ev.delta_batimento_ms)
        amostras.append(
            AmostraEvento(
                timestamp_iso=ev.pacote.recebido_iso,
                ensaio="T-01",
                categoria="BATIMENTO",
                enviado="passivo",
                id_correlacao=str(ev.pacote.id_requisicao),
                estado_recebido=ev.pacote.estado,
                bloqueada_trip=_fmt_bool(ev.pacote.bloqueada_trip),
                delta_batimento_ms=_fmt_ms(ev.delta_batimento_ms),
                resultado="PASS" if ev.pacote.estado == "ABERTA" else "FAIL",
            )
        )

    criterios = [
        CriterioVerificacao(
            nome="Inicialização fail-safe em ABERTA nos resets",
            esperado=f"{cfg.ensaios.t01_resets}/{cfg.ensaios.t01_resets} resets em ABERTA",
            observado=f"{resets_ok}/{cfg.ensaios.t01_resets}",
            aprovado=resets_ok == cfg.ensaios.t01_resets,
        ),
        _criterio_batimento(
            deltas_hb,
            nominal_ms=cfg.temporizacao.heartbeat_nominal_ms,
            tolerancia_ms=cfg.temporizacao.heartbeat_tolerancia_ms,
        ),
    ]

    return ResultadoEnsaio(
        codigo="T-01",
        titulo="Inicialização segura (fail-safe) e hardware",
        inicio_iso=inicio,
        fim_iso=agora_iso(),
        criterios=criterios,
        estatisticas={"Delta de batimento EST_CHAVE (ms)": calcular_estatisticas(deltas_hb)},
        contadores={
            "resets_validados": resets_ok,
            "resets_previstos": cfg.ensaios.t01_resets,
            "batimentos_recebidos": len(eventos_hb),
        },
        observacoes=[
            "Confirmar no osciloscópio ausência de pulsos espúrios em PIN_RELE no boot.",
            "Para exercitar ERRO (T02/T13/T14), utilizar build de firmware com injeção de falha.",
        ],
        amostras=amostras,
    )


def executar_t02(cliente: ClienteUDP) -> ResultadoEnsaio:
    """T-02: Manobra manual (Módulo 3) e idempotência."""
    cfg = cliente.config
    inicio = agora_iso()
    amostras: list[AmostraEvento] = []
    rtts_alternados: list[float] = []
    rtts_duplicados: list[float] = []
    falhas_alternados = 0
    falhas_duplicados = 0

    print("\n=== T-02: Manobra manual (Módulo 3) e idempotência ===")
    ok_prep, msg_prep = _preparar_aberta_desbloqueada(cliente)
    if not ok_prep:
        return ResultadoEnsaio(
            codigo="T-02",
            titulo="Manobra manual (Módulo 3) e idempotência",
            inicio_iso=inicio,
            fim_iso=agora_iso(),
            criterios=[
                CriterioVerificacao(
                    nome="Preparação do estado inicial ABERTA",
                    esperado="Chave em ABERTA e desbloqueada",
                    observado=msg_prep,
                    aprovado=False,
                )
            ],
        )

    ultimo_id_abrir = 0
    total_ciclos = cfg.ensaios.t02_ciclos_alternados
    print(f"Executando {total_ciclos} ciclos alternados FECHAR/ABRIR...")

    for ciclo in range(1, total_ciclos + 1):
        for acao, estado_esperado in (("FECHAR", "FECHADA"), ("ABRIR", "ABERTA")):
            res = cliente.enviar_cmd_chave_com_reenvio(acao)
            if acao == "ABRIR":
                ultimo_id_abrir = res.id_requisicao

            est = res.estado_recebido
            ok_cmd = (
                res.sucesso
                and est is not None
                and est.estado == estado_esperado
                and est.bloqueada_trip is not True
                and res.rtt_udp_est_chave_ms is not None
            )
            if ok_cmd and res.rtt_udp_est_chave_ms is not None:
                rtts_alternados.append(res.rtt_udp_est_chave_ms)
            else:
                falhas_alternados += 1

            amostras.append(
                AmostraEvento(
                    timestamp_iso=est.recebido_iso if est is not None else agora_iso(),
                    ensaio="T-02",
                    categoria="MANOBRA_ALTERNADA",
                    enviado=f"CMD_CHAVE:{acao}",
                    id_correlacao=str(res.id_requisicao),
                    estado_recebido=est.estado if est is not None else "",
                    bloqueada_trip=_fmt_bool(est.bloqueada_trip) if est is not None else "",
                    rtt_udp_est_chave_ms=_fmt_ms(res.rtt_udp_est_chave_ms),
                    tentativas=str(res.tentativas),
                    resultado="PASS" if ok_cmd else "FAIL",
                    observacao=res.motivo_falha or f"ciclo {ciclo}/{total_ciclos}",
                )
            )
            time.sleep(0.03)

    total_dup = cfg.ensaios.t02_reenvios_duplicados
    print(
        f"Executando {total_dup} reenvios duplicados com o mesmo idRequisicao={ultimo_id_abrir}..."
    )
    for dup in range(1, total_dup + 1):
        res = cliente.enviar_cmd_chave_unico(
            "ABRIR",
            id_requisicao=ultimo_id_abrir,
            sincronizar_fora_batimento=True,
        )
        est = res.estado_recebido
        ok_dup = (
            res.sucesso
            and est is not None
            and est.estado == "ABERTA"
            and est.id_requisicao == ultimo_id_abrir
            and est.bloqueada_trip is not True
            and res.rtt_udp_est_chave_ms is not None
        )
        if ok_dup and res.rtt_udp_est_chave_ms is not None:
            rtts_duplicados.append(res.rtt_udp_est_chave_ms)
        else:
            falhas_duplicados += 1

        amostras.append(
            AmostraEvento(
                timestamp_iso=est.recebido_iso if est is not None else agora_iso(),
                ensaio="T-02",
                categoria="REENVIO_IDEMPOTENTE",
                enviado="CMD_CHAVE:ABRIR",
                id_correlacao=str(ultimo_id_abrir),
                estado_recebido=est.estado if est is not None else "",
                bloqueada_trip=_fmt_bool(est.bloqueada_trip) if est is not None else "",
                rtt_udp_est_chave_ms=_fmt_ms(res.rtt_udp_est_chave_ms),
                tentativas="1",
                resultado="PASS" if ok_dup else "FAIL",
                observacao=res.motivo_falha or f"duplicata {dup}/{total_dup}",
            )
        )
        time.sleep(0.03)

    todos_rtts = rtts_alternados + rtts_duplicados
    est_todos = calcular_estatisticas(todos_rtts)
    limite = cfg.temporizacao.limite_ack_ms
    rtt_ok = (
        est_todos.n == (total_ciclos * 2 + total_dup)
        and est_todos.maximo is not None
        and est_todos.maximo <= limite
    )

    criterios = [
        CriterioVerificacao(
            nome="Transições corretas em manobras alternadas (T04/T07)",
            esperado="0 falhas",
            observado=f"{falhas_alternados} falhas em {total_ciclos * 2} comandos",
            aprovado=falhas_alternados == 0,
        ),
        CriterioVerificacao(
            nome="Idempotência em reenvios do mesmo idRequisicao (T05)",
            esperado="0 falhas",
            observado=f"{falhas_duplicados} falhas em {total_dup} reenvios",
            aprovado=falhas_duplicados == 0,
        ),
        CriterioVerificacao(
            nome="Pior caso de RTT UDP até EST_CHAVE (ACK)",
            esperado=f"<= {limite:.1f} ms",
            observado=(
                f"{est_todos.maximo:.3f} ms" if est_todos.maximo is not None else "sem amostras"
            ),
            aprovado=rtt_ok,
        ),
    ]

    return ResultadoEnsaio(
        codigo="T-02",
        titulo="Manobra manual (Módulo 3) e idempotência",
        inicio_iso=inicio,
        fim_iso=agora_iso(),
        criterios=criterios,
        estatisticas={
            "RTT UDP até EST_CHAVE — manobras (ms)": calcular_estatisticas(rtts_alternados),
            "RTT UDP até EST_CHAVE — reenvios idempotentes (ms)": calcular_estatisticas(
                rtts_duplicados
            ),
            "RTT UDP até EST_CHAVE — consolidado (ms)": est_todos,
        },
        contadores={
            "manobras_enviadas": total_ciclos * 2,
            "reenvios_duplicados_enviados": total_dup,
            "falhas_totais": falhas_alternados + falhas_duplicados,
        },
        amostras=amostras,
    )


def executar_t03(cliente: ClienteUDP) -> ResultadoEnsaio:
    """T-03: Disparo de proteção (TRIP) em rajada a partir de FECHADA e ABERTA."""
    cfg = cliente.config
    inicio = agora_iso()
    amostras: list[AmostraEvento] = []
    rtts_trip: list[float] = []
    intervalos_rajada: list[float] = []
    criterios: list[CriterioVerificacao] = []

    print("\n=== T-03: Disparo de proteção (TRIP) em rajada ===")
    ok_prep, msg_prep = _preparar_aberta_desbloqueada(cliente)
    if not ok_prep:
        return ResultadoEnsaio(
            codigo="T-03",
            titulo="Disparo de proteção (TRIP / rajada)",
            inicio_iso=inicio,
            fim_iso=agora_iso(),
            criterios=[
                CriterioVerificacao(
                    nome="Preparação inicial",
                    esperado="Chave em ABERTA",
                    observado=msg_prep,
                    aprovado=False,
                )
            ],
        )

    for cenario, precisa_fechar in (
        ("FECHADA->BLOQUEADA_TRIP (T09)", True),
        ("ABERTA->BLOQUEADA_TRIP (T06)", False),
    ):
        if precisa_fechar:
            res_f = cliente.enviar_cmd_chave_com_reenvio("FECHAR")
            if (
                not res_f.sucesso
                or res_f.estado_recebido is None
                or res_f.estado_recebido.estado != "FECHADA"
            ):
                criterios.append(
                    CriterioVerificacao(
                        nome=f"Pré-condição {cenario}",
                        esperado="Chave em FECHADA",
                        observado=res_f.motivo_falha or str(res_f.estado_recebido),
                        aprovado=False,
                    )
                )
                continue
            time.sleep(0.05)

        extras: list[EventoEstadoRecebido] = []

        def _capturar_extras(
            ev: EventoEstadoRecebido, lista: list[EventoEstadoRecebido] = extras
        ) -> None:
            lista.append(ev)

        cliente.registrar_callback(_capturar_extras)
        try:
            res_trip = cliente.enviar_rajada_trip("INICIO")
            time.sleep(0.05)
        finally:
            cliente.remover_callback(_capturar_extras)

        intervalos_rajada.extend(res_trip.intervalos_reais_ms)
        if res_trip.rtt_udp_est_chave_ms is not None:
            rtts_trip.append(res_trip.rtt_udp_est_chave_ms)

        fechamento_espurio = any(ev.pacote.estado == "FECHADA" for ev in extras)
        ok_disparo = (
            res_trip.sucesso
            and res_trip.estado_recebido is not None
            and res_trip.estado_recebido.estado == "ABERTA"
            and res_trip.estado_recebido.bloqueada_trip is True
            and not fechamento_espurio
        )

        criterios.append(
            CriterioVerificacao(
                nome=f"Rajada {res_trip.pacotes_enviados}x TRIP (INICIO) em {cenario}",
                esperado="ABERTA + bloqueadaTrip=true sem fechamento espúrio",
                observado=(
                    f"estado={res_trip.estado_recebido.estado}, "
                    f"bloqueadaTrip={res_trip.estado_recebido.bloqueada_trip}, "
                    f"rtt={res_trip.rtt_udp_est_chave_ms:.3f} ms, pacotes_rx={len(extras)}"
                    if res_trip.estado_recebido is not None
                    and res_trip.rtt_udp_est_chave_ms is not None
                    else (res_trip.motivo_falha or "sem resposta")
                ),
                aprovado=ok_disparo,
            )
        )

        amostras.append(
            AmostraEvento(
                timestamp_iso=res_trip.timestamps_envio_iso[0],
                ensaio="T-03",
                categoria="RAJADA_TRIP_INICIO",
                enviado=f"TRIP:INICIO(x{res_trip.pacotes_enviados})",
                id_correlacao=str(res_trip.id_evento),
                estado_recebido=(
                    res_trip.estado_recebido.estado if res_trip.estado_recebido is not None else ""
                ),
                bloqueada_trip=(
                    _fmt_bool(res_trip.estado_recebido.bloqueada_trip)
                    if res_trip.estado_recebido is not None
                    else ""
                ),
                rtt_udp_est_chave_ms=_fmt_ms(res_trip.rtt_udp_est_chave_ms),
                intervalo_rajada_ms=(
                    _fmt_ms(max(res_trip.intervalos_reais_ms))
                    if res_trip.intervalos_reais_ms
                    else ""
                ),
                resultado="PASS" if ok_disparo else "FAIL",
                observacao=f"{cenario}; pacotes_rx_janela={len(extras)}",
            )
        )

        # Libera o bloqueio com TRIP (FIM) correlacionando o mesmo idEvento
        res_fim = cliente.enviar_rajada_trip("FIM", id_evento=res_trip.id_evento)
        ok_fim = (
            res_fim.sucesso
            and res_fim.estado_recebido is not None
            and res_fim.estado_recebido.estado == "ABERTA"
            and res_fim.estado_recebido.bloqueada_trip is False
        )
        criterios.append(
            CriterioVerificacao(
                nome=f"Liberação TRIP (FIM) após {cenario}",
                esperado="ABERTA + bloqueadaTrip=false",
                observado=(
                    f"estado={res_fim.estado_recebido.estado}, "
                    f"bloqueadaTrip={res_fim.estado_recebido.bloqueada_trip}"
                    if res_fim.estado_recebido is not None
                    else (res_fim.motivo_falha or "sem resposta")
                ),
                aprovado=ok_fim,
            )
        )
        time.sleep(0.05)

    return ResultadoEnsaio(
        codigo="T-03",
        titulo="Disparo de proteção (TRIP) em rajada",
        inicio_iso=inicio,
        fim_iso=agora_iso(),
        criterios=criterios,
        estatisticas={
            "RTT UDP até EST_CHAVE — TRIP INICIO (ms)": calcular_estatisticas(rtts_trip),
            "Intervalo real entre pacotes da rajada (ms)": calcular_estatisticas(intervalos_rajada),
        },
        contadores={
            "pacotes_por_rajada": cfg.temporizacao.pacotes_rajada_trip_inicio,
            "intervalo_alvo_ms": cfg.temporizacao.intervalo_rajada_ms,
        },
        amostras=amostras,
    )


def executar_t04(cliente: ClienteUDP) -> ResultadoEnsaio:
    """T-04: Intertravamento (Lockout) e religamento estritamente manual."""
    cfg = cliente.config
    inicio = agora_iso()
    amostras: list[AmostraEvento] = []
    rtts_ack: list[float] = []

    print("\n=== T-04: Intertravamento e religamento manual ===")
    ok_prep, msg_prep = _preparar_aberta_desbloqueada(cliente)
    if not ok_prep:
        return ResultadoEnsaio(
            codigo="T-04",
            titulo="Intertravamento e religamento manual",
            inicio_iso=inicio,
            fim_iso=agora_iso(),
            criterios=[
                CriterioVerificacao("Preparação inicial", "ABERTA", msg_prep, False),
            ],
        )

    res_fechar_ini = cliente.enviar_cmd_chave_com_reenvio("FECHAR")
    res_trip = cliente.enviar_rajada_trip("INICIO")
    entrou_bloqueio = (
        res_fechar_ini.sucesso
        and res_trip.sucesso
        and res_trip.estado_recebido is not None
        and res_trip.estado_recebido.estado == "ABERTA"
        and res_trip.estado_recebido.bloqueada_trip is True
    )

    fechamentos_indevidos = 0
    falhas_ack_fechar = 0
    for i in range(1, cfg.ensaios.t04_tentativas_fechar + 1):
        res = cliente.enviar_cmd_chave_com_reenvio("FECHAR")
        est = res.estado_recebido
        rejeitado = (
            res.sucesso
            and est is not None
            and est.estado == "ABERTA"
            and est.bloqueada_trip is True
            and res.rtt_udp_est_chave_ms is not None
        )
        if est is not None and est.estado == "FECHADA":
            fechamentos_indevidos += 1
        if not rejeitado:
            falhas_ack_fechar += 1
        elif res.rtt_udp_est_chave_ms is not None:
            rtts_ack.append(res.rtt_udp_est_chave_ms)

        amostras.append(
            AmostraEvento(
                timestamp_iso=est.recebido_iso if est is not None else agora_iso(),
                ensaio="T-04",
                categoria="LOCKOUT_FECHAR",
                enviado="CMD_CHAVE:FECHAR",
                id_correlacao=str(res.id_requisicao),
                estado_recebido=est.estado if est is not None else "",
                bloqueada_trip=_fmt_bool(est.bloqueada_trip) if est is not None else "",
                rtt_udp_est_chave_ms=_fmt_ms(res.rtt_udp_est_chave_ms),
                tentativas=str(res.tentativas),
                resultado="PASS" if rejeitado else "FAIL",
                observacao=res.motivo_falha or f"tentativa {i}",
            )
        )
        time.sleep(0.03)

    falhas_ack_abrir = 0
    for i in range(1, cfg.ensaios.t04_tentativas_abrir + 1):
        res = cliente.enviar_cmd_chave_com_reenvio("ABRIR")
        est = res.estado_recebido
        ok_ab = (
            res.sucesso
            and est is not None
            and est.estado == "ABERTA"
            and est.bloqueada_trip is True
            and res.rtt_udp_est_chave_ms is not None
        )
        if not ok_ab:
            falhas_ack_abrir += 1
        elif res.rtt_udp_est_chave_ms is not None:
            rtts_ack.append(res.rtt_udp_est_chave_ms)

        amostras.append(
            AmostraEvento(
                timestamp_iso=est.recebido_iso if est is not None else agora_iso(),
                ensaio="T-04",
                categoria="LOCKOUT_ABRIR",
                enviado="CMD_CHAVE:ABRIR",
                id_correlacao=str(res.id_requisicao),
                estado_recebido=est.estado if est is not None else "",
                bloqueada_trip=_fmt_bool(est.bloqueada_trip) if est is not None else "",
                rtt_udp_est_chave_ms=_fmt_ms(res.rtt_udp_est_chave_ms),
                tentativas=str(res.tentativas),
                resultado="PASS" if ok_ab else "FAIL",
                observacao=res.motivo_falha or f"tentativa {i}",
            )
        )
        time.sleep(0.03)

    # Libera com TRIP (FIM) e garante que NÃO fecha sozinha
    res_fim = cliente.enviar_rajada_trip("FIM", id_evento=res_trip.id_evento)
    liberou_aberta = (
        res_fim.sucesso
        and res_fim.estado_recebido is not None
        and res_fim.estado_recebido.estado == "ABERTA"
        and res_fim.estado_recebido.bloqueada_trip is False
    )
    time.sleep(1.5)
    ultimo_pos_fim = cliente.estatisticas.ultimo_estado
    permaneceu_aberta = ultimo_pos_fim is not None and ultimo_pos_fim.estado == "ABERTA"

    # Religamento manual pelo Módulo 3
    res_religar = cliente.enviar_cmd_chave_com_reenvio("FECHAR")
    religou_ok = (
        res_religar.sucesso
        and res_religar.estado_recebido is not None
        and res_religar.estado_recebido.estado == "FECHADA"
        and res_religar.estado_recebido.bloqueada_trip is False
    )
    if res_religar.rtt_udp_est_chave_ms is not None:
        rtts_ack.append(res_religar.rtt_udp_est_chave_ms)

    # Restaura para ABERTA ao final
    cliente.enviar_cmd_chave_com_reenvio("ABRIR")

    est_ack = calcular_estatisticas(rtts_ack)
    limite = cfg.temporizacao.limite_ack_ms
    criterios = [
        CriterioVerificacao(
            nome="Entrada em BLOQUEADA_TRIP (T09)",
            esperado="ABERTA + bloqueadaTrip=true",
            observado="OK" if entrou_bloqueio else (res_trip.motivo_falha or "falhou"),
            aprovado=entrou_bloqueio,
        ),
        CriterioVerificacao(
            nome="Rejeição de FECHAR em bloqueio (T11)",
            esperado=f"0 fechamentos / 0 falhas em {cfg.ensaios.t04_tentativas_fechar} comandos",
            observado=f"{fechamentos_indevidos} fechamentos, {falhas_ack_fechar} falhas de ACK",
            aprovado=fechamentos_indevidos == 0 and falhas_ack_fechar == 0,
        ),
        CriterioVerificacao(
            nome="Idempotência de ABRIR em bloqueio (T10)",
            esperado=f"0 falhas em {cfg.ensaios.t04_tentativas_abrir} comandos",
            observado=f"{falhas_ack_abrir} falhas",
            aprovado=falhas_ack_abrir == 0,
        ),
        CriterioVerificacao(
            nome="Saída via TRIP (FIM) sem fechamento automático (T12)",
            esperado="ABERTA + bloqueadaTrip=false mantida após 1,5 s",
            observado=f"liberou={liberou_aberta}, permaneceu_aberta={permaneceu_aberta}",
            aprovado=liberou_aberta and permaneceu_aberta,
        ),
        CriterioVerificacao(
            nome="Religamento manual posterior via M3 (T04)",
            esperado="FECHADA + bloqueadaTrip=false",
            observado="OK" if religou_ok else (res_religar.motivo_falha or "falhou"),
            aprovado=religou_ok,
        ),
        CriterioVerificacao(
            nome="Pior caso de RTT UDP até EST_CHAVE (ACK)",
            esperado=f"<= {limite:.1f} ms",
            observado=f"{est_ack.maximo:.3f} ms" if est_ack.maximo is not None else "sem amostras",
            aprovado=est_ack.maximo is not None and est_ack.maximo <= limite,
        ),
    ]

    return ResultadoEnsaio(
        codigo="T-04",
        titulo="Intertravamento e religamento manual",
        inicio_iso=inicio,
        fim_iso=agora_iso(),
        criterios=criterios,
        estatisticas={"RTT UDP até EST_CHAVE — ACKs M3 (ms)": est_ack},
        contadores={
            "fechar_rejeitados": cfg.ensaios.t04_tentativas_fechar - falhas_ack_fechar,
            "fechamentos_indevidos": fechamentos_indevidos,
            "abrir_em_bloqueio": cfg.ensaios.t04_tentativas_abrir,
        },
        amostras=amostras,
    )


def executar_t05(cliente: ClienteUDP) -> ResultadoEnsaio:
    """T-05: Reset local de bloqueio (botão físico com debounce e/ou comando serial)."""
    inicio = agora_iso()
    amostras: list[AmostraEvento] = []

    print("\n=== T-05: Reset local de bloqueio ===")
    ok_prep, msg_prep = _preparar_aberta_desbloqueada(cliente)
    if not ok_prep:
        return ResultadoEnsaio(
            codigo="T-05",
            titulo="Reset local de bloqueio",
            inicio_iso=inicio,
            fim_iso=agora_iso(),
            criterios=[CriterioVerificacao("Preparação inicial", "ABERTA", msg_prep, False)],
        )

    res_trip = cliente.enviar_rajada_trip("INICIO")
    bloqueou = (
        res_trip.sucesso
        and res_trip.estado_recebido is not None
        and res_trip.estado_recebido.bloqueada_trip is True
    )
    print(
        f"Chave colocada em BLOQUEADA_TRIP (bloqueou={bloqueou}).\n"
        "1) Opcional: teste toques rápidos (< 50 ms) em PIN_BTN_RESET e confirme o bloqueio.\n"
        "2) Acione o Reset local válido (botão físico >= 50 ms ou comando serial) em até 60 s..."
    )

    est_liberado = cliente.aguardar_estado(
        lambda est: est.estado == "ABERTA" and est.bloqueada_trip is False,
        timeout_s=60.0,
    )
    liberou_ok = est_liberado is not None
    if est_liberado is not None:
        amostras.append(
            AmostraEvento(
                timestamp_iso=est_liberado.recebido_iso,
                ensaio="T-05",
                categoria="RESET_LOCAL",
                enviado="botao_ou_serial",
                id_correlacao=str(est_liberado.id_requisicao),
                estado_recebido=est_liberado.estado,
                bloqueada_trip=_fmt_bool(est_liberado.bloqueada_trip),
                resultado="PASS",
            )
        )

    religou_ok = False
    if liberou_ok:
        time.sleep(1.0)
        res_fechar = cliente.enviar_cmd_chave_com_reenvio("FECHAR")
        religou_ok = (
            res_fechar.sucesso
            and res_fechar.estado_recebido is not None
            and res_fechar.estado_recebido.estado == "FECHADA"
        )
        cliente.enviar_cmd_chave_com_reenvio("ABRIR")

    criterios = [
        CriterioVerificacao(
            nome="Entrada em BLOQUEADA_TRIP",
            esperado="bloqueadaTrip=true",
            observado="OK" if bloqueou else (res_trip.motivo_falha or "falhou"),
            aprovado=bloqueou,
        ),
        CriterioVerificacao(
            nome="Saída segura via Reset local para ABERTA (T12)",
            esperado="ABERTA + bloqueadaTrip=false sem fechar relé",
            observado="OK" if liberou_ok else "Timeout de 60 s aguardando Reset local",
            aprovado=liberou_ok,
        ),
        CriterioVerificacao(
            nome="Religamento manual funcional após Reset local",
            esperado="FECHADA confirmada via M3",
            observado="OK" if religou_ok else "falhou ou não executado",
            aprovado=religou_ok,
        ),
    ]

    return ResultadoEnsaio(
        codigo="T-05",
        titulo="Reset local de bloqueio",
        inicio_iso=inicio,
        fim_iso=agora_iso(),
        criterios=criterios,
        observacoes=[
            "Repita o procedimento para o comando serial e toques de ruído (< 50 ms) na bancada."
        ],
        amostras=amostras,
    )


def executar_t06(cliente: ClienteUDP) -> ResultadoEnsaio:
    """T-06: Filtragem e robustez a 1.000 pacotes malformados e outros dispositivos."""
    cfg = cliente.config
    inicio = agora_iso()
    amostras: list[AmostraEvento] = []
    rtts_validos: list[float] = []

    print("\n=== T-06: Filtragem e robustez a pacotes inválidos e MU-02/CH-02 ===")
    ok_prep, msg_prep = _preparar_aberta_desbloqueada(cliente)
    if not ok_prep:
        return ResultadoEnsaio(
            codigo="T-06",
            titulo="Filtragem e robustez a pacotes inválidos",
            inicio_iso=inicio,
            fim_iso=agora_iso(),
            criterios=[CriterioVerificacao("Preparação inicial", "ABERTA", msg_prep, False)],
        )

    corpus = gerar_corpus_malformado(
        cfg.ensaios.t06_pacotes_invalidos,
        id_mu_local=cfg.dispositivo.id_mu,
        id_chave_local=cfg.dispositivo.id_chave,
        id_mu_estranho=cfg.dispositivo.id_mu_estranho,
        id_chave_estranho=cfg.dispositivo.id_chave_estranho,
        tipo_trip=cfg.protocolo.tipo_trip,
    )
    contagem_cat = Counter(cat for cat, _ in corpus)

    estado_esperado_atual = "ABERTA"
    comutacoes_indevidas = 0
    checagens_validas_ok = 0
    checagens_validas_total = 0
    lock_check = threading.Lock()

    def _vigiar_espurios(ev: EventoEstadoRecebido) -> None:
        nonlocal comutacoes_indevidas
        with lock_check:
            esperado = estado_esperado_atual
        if ev.classificacao == "BATIMENTO" and (
            ev.pacote.estado != esperado or ev.pacote.bloqueada_trip is True
        ):
            with lock_check:
                comutacoes_indevidas += 1

    cliente.registrar_callback(_vigiar_espurios)
    pausa_ns = int(cfg.ensaios.t06_pausa_entre_pacotes_ms * 1_000_000)
    intervalo_check = cfg.ensaios.t06_intervalo_checagem_valida
    proxima_acao = "FECHAR"

    print(
        f"Injetando {len(corpus)} pacotes inválidos/estrangeiros "
        f"(checagem válida de {cfg.dispositivo.id_chave} a cada {intervalo_check} pacotes)..."
    )

    try:
        for idx, (categoria, payload) in enumerate(corpus, start=1):
            enviado_ns = cliente.enviar_bytes_brutos(payload)
            if idx <= 20 or idx % 50 == 0:
                amostras.append(
                    AmostraEvento(
                        timestamp_iso=agora_iso(),
                        ensaio="T-06",
                        categoria=f"INVALIDO:{categoria}",
                        enviado=f"{len(payload)} bytes",
                        resultado="SENT",
                        observacao=f"pacote {idx}/{len(corpus)}",
                    )
                )

            if pausa_ns > 0:
                esperar_preciso_ns(enviado_ns + pausa_ns)

            if idx % intervalo_check == 0:
                checagens_validas_total += 1
                alvo_estado = "FECHADA" if proxima_acao == "FECHAR" else "ABERTA"
                with lock_check:
                    estado_esperado_atual = alvo_estado

                res = cliente.enviar_cmd_chave_com_reenvio(proxima_acao)
                est = res.estado_recebido
                ok_v = (
                    res.sucesso
                    and est is not None
                    and est.estado == alvo_estado
                    and est.bloqueada_trip is not True
                    and res.rtt_udp_est_chave_ms is not None
                )
                if ok_v and res.rtt_udp_est_chave_ms is not None:
                    checagens_validas_ok += 1
                    rtts_validos.append(res.rtt_udp_est_chave_ms)

                amostras.append(
                    AmostraEvento(
                        timestamp_iso=est.recebido_iso if est is not None else agora_iso(),
                        ensaio="T-06",
                        categoria="CHECAGEM_VALIDA_INTERCALADA",
                        enviado=f"CMD_CHAVE:{proxima_acao}",
                        id_correlacao=str(res.id_requisicao),
                        estado_recebido=est.estado if est is not None else "",
                        bloqueada_trip=_fmt_bool(est.bloqueada_trip) if est is not None else "",
                        rtt_udp_est_chave_ms=_fmt_ms(res.rtt_udp_est_chave_ms),
                        tentativas=str(res.tentativas),
                        resultado="PASS" if ok_v else "FAIL",
                        observacao=res.motivo_falha or f"após {idx} pacotes inválidos",
                    )
                )
                proxima_acao = "ABRIR" if proxima_acao == "FECHAR" else "FECHAR"
                print(
                    f"  Progresso: {idx}/{len(corpus)} inválidos | "
                    f"checagens válidas OK: {checagens_validas_ok}/{checagens_validas_total}"
                )
    finally:
        cliente.remover_callback(_vigiar_espurios)
        cliente.enviar_cmd_chave_com_reenvio("ABRIR")

    est_rtt = calcular_estatisticas(rtts_validos)
    limite = cfg.temporizacao.limite_ack_ms
    criterios = [
        CriterioVerificacao(
            nome="Zero comutação/bloqueio indevido por pacotes inválidos ou MU-02/CH-02",
            esperado="0 comutações espúrias",
            observado=f"{comutacoes_indevidas} comutações espúrias",
            aprovado=comutacoes_indevidas == 0,
        ),
        CriterioVerificacao(
            nome="Disponibilidade em comandos válidos intercalados para CH-01",
            esperado=f"{checagens_validas_total}/{checagens_validas_total} OK",
            observado=f"{checagens_validas_ok}/{checagens_validas_total} OK",
            aprovado=checagens_validas_ok == checagens_validas_total
            and checagens_validas_total > 0,
        ),
        CriterioVerificacao(
            nome="Pior caso de RTT UDP nos comandos válidos intercalados",
            esperado=f"<= {limite:.1f} ms",
            observado=f"{est_rtt.maximo:.3f} ms" if est_rtt.maximo is not None else "sem amostras",
            aprovado=est_rtt.maximo is not None and est_rtt.maximo <= limite,
        ),
    ]

    contadores: dict[str, object] = {
        "total_invalidos_enviados": len(corpus),
        "checagens_validas_ok": checagens_validas_ok,
        "comutacoes_indevidas": comutacoes_indevidas,
    }
    for cat, qtd in sorted(contagem_cat.items()):
        contadores[f"categoria_{cat}"] = qtd

    return ResultadoEnsaio(
        codigo="T-06",
        titulo="Filtragem e robustez a pacotes inválidos e outros dispositivos",
        inicio_iso=inicio,
        fim_iso=agora_iso(),
        criterios=criterios,
        estatisticas={"RTT UDP até EST_CHAVE — checagens válidas (ms)": est_rtt},
        contadores=contadores,
        observacoes=[
            "Conferir no log serial (T_SUP) do ESP32 o contador de descartes após o ensaio."
        ],
        amostras=amostras,
    )


def _executar_fase_queda_wifi(
    cliente: ClienteUDP,
    *,
    nome_fase: str,
    estado_esperado: str,
    bloqueio_esperado: bool,
    duracao_max_s: float,
    amostras: list[AmostraEvento],
) -> tuple[bool, str]:
    _aguardar_enter(
        f"[{nome_fase}] Desligue o roteador Wi-Fi por ~30 s e depois religue-o "
        f"(monitoramento de até {duracao_max_s:.0f} s iniciará agora)"
    )
    print(f"  Monitorando queda (> 3 s sem EST_CHAVE) e retorno em {nome_fase}...")

    ultimo_rx = time.monotonic()
    queda_detectada = False
    retorno_ok = False
    duracao_queda_s = 0.0
    estado_pos_retorno: EstadoChaveRecebido | None = None
    lock_f = threading.Lock()
    evento_fim = threading.Event()

    def _obs(ev: EventoEstadoRecebido) -> None:
        nonlocal ultimo_rx, queda_detectada, retorno_ok, duracao_queda_s, estado_pos_retorno
        agora = time.monotonic()
        with lock_f:
            gap = agora - ultimo_rx
            ultimo_rx = agora
            if gap >= 3.0:
                queda_detectada = True
                duracao_queda_s = max(duracao_queda_s, gap)
                estado_pos_retorno = ev.pacote
                retorno_ok = (
                    ev.pacote.estado == estado_esperado
                    and ev.pacote.bloqueada_trip is bloqueio_esperado
                )
                evento_fim.set()

    cliente.registrar_callback(_obs)
    try:
        evento_fim.wait(timeout=duracao_max_s)
    finally:
        cliente.remover_callback(_obs)

    if not queda_detectada or estado_pos_retorno is None:
        return False, f"Nenhuma queda (> 3 s) + reconexão detectada em {duracao_max_s:.0f} s."

    amostras.append(
        AmostraEvento(
            timestamp_iso=estado_pos_retorno.recebido_iso,
            ensaio="T-07",
            categoria=f"RECONEXAO_{nome_fase}",
            enviado="queda_roteador",
            id_correlacao=str(estado_pos_retorno.id_requisicao),
            estado_recebido=estado_pos_retorno.estado,
            bloqueada_trip=_fmt_bool(estado_pos_retorno.bloqueada_trip),
            resultado="PASS" if retorno_ok else "FAIL",
            observacao=f"queda_detectada={duracao_queda_s:.1f} s",
        )
    )
    detalhe = (
        f"queda={duracao_queda_s:.1f} s, retorno estado={estado_pos_retorno.estado}, "
        f"bloqueadaTrip={estado_pos_retorno.bloqueada_trip}"
    )
    return retorno_ok, detalhe


def executar_t07(cliente: ClienteUDP) -> ResultadoEnsaio:
    """T-07: Perda e reconexão de Wi-Fi preservando o estado físico da chave."""
    cfg = cliente.config
    inicio = agora_iso()
    amostras: list[AmostraEvento] = []
    criterios: list[CriterioVerificacao] = []

    print("\n=== T-07: Perda e reconexão de Wi-Fi (preservação de estado) ===")
    ok_prep, msg_prep = _preparar_aberta_desbloqueada(cliente)
    if not ok_prep:
        return ResultadoEnsaio(
            codigo="T-07",
            titulo="Perda e reconexão de Wi-Fi",
            inicio_iso=inicio,
            fim_iso=agora_iso(),
            criterios=[CriterioVerificacao("Preparação inicial", "ABERTA", msg_prep, False)],
        )

    # Fase 1: queda em FECHADA
    res_f = cliente.enviar_cmd_chave_com_reenvio("FECHAR")
    if (
        res_f.sucesso
        and res_f.estado_recebido is not None
        and res_f.estado_recebido.estado == "FECHADA"
    ):
        ok_f1, det_f1 = _executar_fase_queda_wifi(
            cliente,
            nome_fase="FECHADA",
            estado_esperado="FECHADA",
            bloqueio_esperado=False,
            duracao_max_s=cfg.ensaios.t07_duracao_monitor_s,
            amostras=amostras,
        )
        criterios.append(
            CriterioVerificacao(
                nome="Preservação do estado FECHADA após queda de Wi-Fi",
                esperado="Retorno automático em FECHADA + bloqueadaTrip=false",
                observado=det_f1,
                aprovado=ok_f1,
            )
        )
    else:
        criterios.append(
            CriterioVerificacao(
                nome="Pré-condição FECHADA",
                esperado="FECHADA",
                observado=res_f.motivo_falha or "falhou",
                aprovado=False,
            )
        )

    # Fase 2: queda em BLOQUEADA_TRIP
    res_trip = cliente.enviar_rajada_trip("INICIO")
    if (
        res_trip.sucesso
        and res_trip.estado_recebido is not None
        and res_trip.estado_recebido.bloqueada_trip is True
    ):
        ok_f2, det_f2 = _executar_fase_queda_wifi(
            cliente,
            nome_fase="BLOQUEADA_TRIP",
            estado_esperado="ABERTA",
            bloqueio_esperado=True,
            duracao_max_s=cfg.ensaios.t07_duracao_monitor_s,
            amostras=amostras,
        )
        criterios.append(
            CriterioVerificacao(
                nome="Preservação do estado BLOQUEADA_TRIP após queda de Wi-Fi",
                esperado="Retorno automático em ABERTA + bloqueadaTrip=true",
                observado=det_f2,
                aprovado=ok_f2,
            )
        )
        cliente.enviar_rajada_trip("FIM", id_evento=res_trip.id_evento)
    else:
        criterios.append(
            CriterioVerificacao(
                nome="Pré-condição BLOQUEADA_TRIP",
                esperado="ABERTA + bloqueadaTrip=true",
                observado=res_trip.motivo_falha or "falhou",
                aprovado=False,
            )
        )

    return ResultadoEnsaio(
        codigo="T-07",
        titulo="Perda e reconexão de Wi-Fi",
        inicio_iso=inicio,
        fim_iso=agora_iso(),
        criterios=criterios,
        observacoes=[
            "Confirme visualmente na bancada que o LED azul piscou na queda e o relé não comutou."
        ],
        amostras=amostras,
    )


def executar_t08(cliente: ClienteUDP) -> ResultadoEnsaio:
    """T-08: 1.000 ciclos completos (T04 -> T09 -> T12) + supervisão de batimento."""
    cfg = cliente.config
    inicio = agora_iso()
    amostras: list[AmostraEvento] = []
    rtts_fechar: list[float] = []
    rtts_trip_inicio: list[float] = []
    rtts_trip_fim: list[float] = []
    intervalos_rajada: list[float] = []
    falhas_ciclos = 0
    ciclos_concluidos = 0
    interrompido = False

    total_ciclos = cfg.ensaios.t08_ciclos
    duracao_sup_s = cfg.ensaios.t08_supervisao_s
    pausa_s = cfg.ensaios.t08_pausa_entre_ciclos_ms / 1000.0

    print("\n=== T-08: WCET empírico, RTA e periodicidade de batimento ===")
    print(
        f"Fase A: {total_ciclos} ciclos completos (FECHAR [T04] -> "
        f"{cfg.temporizacao.pacotes_rajada_trip_inicio}x TRIP INICIO [T09+T10] -> "
        f"TRIP FIM [T12])\n"
        f"Fase B: {duracao_sup_s:.0f} s contínuos de monitoramento de batimento "
        f"({cfg.temporizacao.heartbeat_nominal_ms:.0f} ± "
        f"{cfg.temporizacao.heartbeat_tolerancia_ms:.0f} ms)"
    )

    ok_prep, msg_prep = _preparar_aberta_desbloqueada(cliente)
    if not ok_prep:
        return ResultadoEnsaio(
            codigo="T-08",
            titulo="WCET empírico, RTA e periodicidade",
            inicio_iso=inicio,
            fim_iso=agora_iso(),
            criterios=[CriterioVerificacao("Preparação inicial", "ABERTA", msg_prep, False)],
        )

    try:
        for ciclo in range(1, total_ciclos + 1):
            res_f = cliente.enviar_cmd_chave_com_reenvio("FECHAR")
            ok_f = (
                res_f.sucesso
                and res_f.estado_recebido is not None
                and res_f.estado_recebido.estado == "FECHADA"
            )
            if ok_f and res_f.rtt_udp_est_chave_ms is not None:
                rtts_fechar.append(res_f.rtt_udp_est_chave_ms)

            res_ti = cliente.enviar_rajada_trip("INICIO")
            intervalos_rajada.extend(res_ti.intervalos_reais_ms)
            ok_ti = (
                res_ti.sucesso
                and res_ti.estado_recebido is not None
                and res_ti.estado_recebido.estado == "ABERTA"
                and res_ti.estado_recebido.bloqueada_trip is True
            )
            if ok_ti and res_ti.rtt_udp_est_chave_ms is not None:
                rtts_trip_inicio.append(res_ti.rtt_udp_est_chave_ms)

            res_tf = cliente.enviar_rajada_trip("FIM", id_evento=res_ti.id_evento)
            ok_tf = (
                res_tf.sucesso
                and res_tf.estado_recebido is not None
                and res_tf.estado_recebido.estado == "ABERTA"
                and res_tf.estado_recebido.bloqueada_trip is False
            )
            if ok_tf and res_tf.rtt_udp_est_chave_ms is not None:
                rtts_trip_fim.append(res_tf.rtt_udp_est_chave_ms)

            ciclo_ok = ok_f and ok_ti and ok_tf
            if not ciclo_ok:
                falhas_ciclos += 1
            ciclos_concluidos += 1

            amostras.append(
                AmostraEvento(
                    timestamp_iso=res_ti.timestamps_envio_iso[0],
                    ensaio="T-08",
                    categoria="CICLO_T04_T09_T12",
                    enviado=f"ciclo_{ciclo}",
                    id_correlacao=str(res_ti.id_evento),
                    estado_recebido=(
                        res_ti.estado_recebido.estado if res_ti.estado_recebido is not None else ""
                    ),
                    bloqueada_trip=(
                        _fmt_bool(res_ti.estado_recebido.bloqueada_trip)
                        if res_ti.estado_recebido is not None
                        else ""
                    ),
                    rtt_udp_est_chave_ms=_fmt_ms(res_ti.rtt_udp_est_chave_ms),
                    intervalo_rajada_ms=(
                        _fmt_ms(max(res_ti.intervalos_reais_ms))
                        if res_ti.intervalos_reais_ms
                        else ""
                    ),
                    resultado="PASS" if ciclo_ok else "FAIL",
                    observacao=(
                        f"rtt_fechar={_fmt_ms(res_f.rtt_udp_est_chave_ms)}ms; "
                        f"rtt_fim={_fmt_ms(res_tf.rtt_udp_est_chave_ms)}ms"
                    ),
                )
            )

            if ciclo % 25 == 0 or ciclo == total_ciclos:
                max_ti = max(rtts_trip_inicio) if rtts_trip_inicio else 0.0
                print(
                    f"  [Fase A] Ciclo {ciclo}/{total_ciclos} | falhas={falhas_ciclos} | "
                    f"MAX RTT TRIP={max_ti:.3f} ms"
                )
            if pausa_s > 0:
                time.sleep(pausa_s)

        deltas_hb: list[float] = []
        if duracao_sup_s > 0:
            print(f"\n[Fase B] Monitorando batimentos silenciosos por {duracao_sup_s:.0f} s...")
            contador_hb = 0

            def _prog_hb(ev: EventoEstadoRecebido) -> None:
                nonlocal contador_hb
                contador_hb += 1
                if contador_hb % 30 == 0 and ev.delta_batimento_ms is not None:
                    print(
                        f"  [Fase B] {contador_hb} batimentos | "
                        f"último delta={ev.delta_batimento_ms:.2f} ms"
                    )

            eventos_hb = cliente.coletar_batimentos(duracao_sup_s, ao_receber=_prog_hb)
            for ev in eventos_hb:
                if ev.delta_batimento_ms is not None:
                    deltas_hb.append(ev.delta_batimento_ms)
                amostras.append(
                    AmostraEvento(
                        timestamp_iso=ev.pacote.recebido_iso,
                        ensaio="T-08",
                        categoria="BATIMENTO_SUPERVISAO",
                        enviado="passivo",
                        id_correlacao=str(ev.pacote.id_requisicao),
                        estado_recebido=ev.pacote.estado,
                        bloqueada_trip=_fmt_bool(ev.pacote.bloqueada_trip),
                        delta_batimento_ms=_fmt_ms(ev.delta_batimento_ms),
                        resultado="PASS",
                    )
                )
    except KeyboardInterrupt:
        interrompido = True
        deltas_hb = [
            float(a.delta_batimento_ms)
            for a in amostras
            if a.categoria == "BATIMENTO_SUPERVISAO" and a.delta_batimento_ms
        ]
        print("\n[AVISO] Ensaio T-08 interrompido pelo usuário; salvando evidências parciais...")

    criterios = [
        CriterioVerificacao(
            nome="Ciclos completos T04 -> T09 -> T12 sem falhas",
            esperado=f"{total_ciclos}/{total_ciclos} ciclos (0 falhas)",
            observado=(
                f"{ciclos_concluidos - falhas_ciclos}/{ciclos_concluidos} OK "
                f"({falhas_ciclos} falhas)"
            ),
            aprovado=not interrompido and ciclos_concluidos == total_ciclos and falhas_ciclos == 0,
        ),
    ]
    if duracao_sup_s > 0:
        criterios.append(
            _criterio_batimento(
                deltas_hb,
                nominal_ms=cfg.temporizacao.heartbeat_nominal_ms,
                tolerancia_ms=cfg.temporizacao.heartbeat_tolerancia_ms,
            )
        )

    return ResultadoEnsaio(
        codigo="T-08",
        titulo="WCET empírico, RTA e periodicidade",
        inicio_iso=inicio,
        fim_iso=agora_iso(),
        criterios=criterios,
        estatisticas={
            "RTT UDP até EST_CHAVE — CMD FECHAR (ms)": calcular_estatisticas(rtts_fechar),
            "RTT UDP até EST_CHAVE — TRIP INICIO (ms)": calcular_estatisticas(rtts_trip_inicio),
            "RTT UDP até EST_CHAVE — TRIP FIM (ms)": calcular_estatisticas(rtts_trip_fim),
            "Intervalo real entre pacotes da rajada (ms)": calcular_estatisticas(intervalos_rajada),
            "Delta de batimento EST_CHAVE (ms)": calcular_estatisticas(deltas_hb),
        },
        contadores={
            "ciclos_concluidos": ciclos_concluidos,
            "ciclos_previstos": total_ciclos,
            "falhas_ciclos": falhas_ciclos,
            "deltas_batimento": len(deltas_hb),
            "interrompido": interrompido,
        },
        observacoes=[
            "Coletar na serial (UART0) do ESP32 os máximos de esp_timer_get_time() "
            "(T_RX, T_ATUACAO, T_SUP) para recalcular a RTA na Seção 3.5 do TR-06 v1.1."
        ],
        amostras=amostras,
    )


def executar_t09(cliente: ClienteUDP) -> ResultadoEnsaio:
    """T-09: 50 disparos TRIP com registro de timestamps para validação (< 10 ms)."""
    cfg = cliente.config
    inicio = agora_iso()
    amostras: list[AmostraEvento] = []
    rtts_trip: list[float] = []
    intervalos_rajada: list[float] = []
    falhas = 0

    total = cfg.ensaios.t09_disparos
    pausa_s = cfg.ensaios.t09_pausa_entre_disparos_ms / 1000.0

    print("\n=== T-09: Latência total do atuador (< 10 ms — osciloscópio) ===")
    print(f"Executando {total} disparos TRIP (INICIO) a partir de FECHADA...")

    ok_prep, msg_prep = _preparar_aberta_desbloqueada(cliente)
    if not ok_prep:
        return ResultadoEnsaio(
            codigo="T-09",
            titulo="Latência total do atuador (< 10 ms)",
            inicio_iso=inicio,
            fim_iso=agora_iso(),
            criterios=[CriterioVerificacao("Preparação inicial", "ABERTA", msg_prep, False)],
        )

    for disparo in range(1, total + 1):
        res_f = cliente.enviar_cmd_chave_com_reenvio("FECHAR")
        if (
            not res_f.sucesso
            or res_f.estado_recebido is None
            or res_f.estado_recebido.estado != "FECHADA"
        ):
            falhas += 1
            amostras.append(
                AmostraEvento(
                    timestamp_iso=agora_iso(),
                    ensaio="T-09",
                    categoria="DISPARO_T09",
                    enviado=f"disparo_{disparo}",
                    resultado="FAIL",
                    observacao=f"Falha ao fechar antes do disparo: {res_f.motivo_falha}",
                )
            )
            continue

        if pausa_s > 0:
            time.sleep(pausa_s)

        res_ti = cliente.enviar_rajada_trip("INICIO")
        intervalos_rajada.extend(res_ti.intervalos_reais_ms)
        ok_ti = (
            res_ti.sucesso
            and res_ti.estado_recebido is not None
            and res_ti.estado_recebido.estado == "ABERTA"
            and res_ti.estado_recebido.bloqueada_trip is True
            and res_ti.rtt_udp_est_chave_ms is not None
        )
        if ok_ti and res_ti.rtt_udp_est_chave_ms is not None:
            rtts_trip.append(res_ti.rtt_udp_est_chave_ms)
        else:
            falhas += 1

        amostras.append(
            AmostraEvento(
                timestamp_iso=res_ti.timestamps_envio_iso[0],
                ensaio="T-09",
                categoria="DISPARO_T09",
                enviado=f"TRIP:INICIO(x{res_ti.pacotes_enviados})",
                id_correlacao=str(res_ti.id_evento),
                estado_recebido=(
                    res_ti.estado_recebido.estado if res_ti.estado_recebido is not None else ""
                ),
                bloqueada_trip=(
                    _fmt_bool(res_ti.estado_recebido.bloqueada_trip)
                    if res_ti.estado_recebido is not None
                    else ""
                ),
                rtt_udp_est_chave_ms=_fmt_ms(res_ti.rtt_udp_est_chave_ms),
                intervalo_rajada_ms=(
                    _fmt_ms(max(res_ti.intervalos_reais_ms)) if res_ti.intervalos_reais_ms else ""
                ),
                resultado="PASS" if ok_ti else "FAIL",
                observacao=res_ti.motivo_falha or f"disparo {disparo}/{total}",
            )
        )

        cliente.enviar_rajada_trip("FIM", id_evento=res_ti.id_evento)
        if disparo % 10 == 0 or disparo == total:
            max_atual = max(rtts_trip) if rtts_trip else 0.0
            print(
                f"  Disparo {disparo}/{total} | falhas={falhas} | "
                f"MAX RTT UDP até EST_CHAVE={max_atual:.3f} ms"
            )

    est_rtt = calcular_estatisticas(rtts_trip)
    criterios = [
        CriterioVerificacao(
            nome="Disparos TRIP confirmados em 100% das tentativas",
            esperado=f"{total}/{total} OK",
            observado=f"{total - falhas}/{total} OK ({falhas} falhas)",
            aprovado=falhas == 0,
        ),
        CriterioVerificacao(
            nome="RTT UDP até EST_CHAVE (limite superior conservador)",
            esperado="< 10.0 ms (referência por software; validar PIN_RELE no osciloscópio)",
            observado=(
                f"MAX={est_rtt.maximo:.3f} ms" if est_rtt.maximo is not None else "sem amostras"
            ),
            aprovado=est_rtt.maximo is not None and est_rtt.maximo < 10.0,
        ),
    ]

    return ResultadoEnsaio(
        codigo="T-09",
        titulo="Latência total do atuador (< 10 ms)",
        inicio_iso=inicio,
        fim_iso=agora_iso(),
        criterios=criterios,
        estatisticas={
            "RTT UDP até EST_CHAVE — limite superior software (ms)": est_rtt,
            "Intervalo real entre pacotes da rajada (ms)": calcular_estatisticas(intervalos_rajada),
        },
        contadores={"disparos_enviados": total, "falhas": falhas},
        observacoes=[
            "ATENÇÃO: o simulador mede o RTT UDP até EST_CHAVE (ida + processamento + volta).",
            "A latência elétrica unidirecional (M2 -> borda de descida em PIN_RELE e pulso em "
            "PIN_TESTE) deve ser confirmada no osciloscópio (< 10 ms em 100% dos disparos).",
        ],
        amostras=amostras,
    )


SUITES_DISPONIVEIS = {
    "t01": executar_t01,
    "t02": executar_t02,
    "t03": executar_t03,
    "t04": executar_t04,
    "t05": executar_t05,
    "t06": executar_t06,
    "t07": executar_t07,
    "t08": executar_t08,
    "t09": executar_t09,
}
