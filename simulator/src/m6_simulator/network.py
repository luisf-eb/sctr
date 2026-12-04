"""Transporte UDP, temporização precisa de rajadas e receptor EST_CHAVE (ADR 0002)."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from m6_simulator.config import ConfigSimulador
from m6_simulator.protocol import (
    EstadoChaveRecebido,
    montar_cmd_chave,
    montar_trip,
    serializar_pacote,
    validar_est_chave,
)


def agora_iso() -> str:
    """Timestamp UTC/local legível em formato ISO 8601 com milissegundos."""
    return datetime.now(UTC).astimezone().isoformat(timespec="milliseconds")


def esperar_preciso_ns(alvo_ns: int) -> None:
    """Espera até `alvo_ns` (base `perf_counter_ns`) minimizando jitter no Windows."""
    while True:
        restante_ns = alvo_ns - time.perf_counter_ns()
        if restante_ns <= 0:
            return
        if restante_ns > 2_500_000:
            time.sleep((restante_ns - 1_500_000) / 1_000_000_000)


@dataclass(frozen=True)
class EventoEstadoRecebido:
    """Pacote EST_CHAVE classificado como Confirmação (ACK) ou Batimento (Heartbeat)."""

    pacote: EstadoChaveRecebido
    classificacao: str  # "CONFIRMACAO" | "BATIMENTO"
    rtt_udp_est_chave_ms: float | None = None
    delta_batimento_ms: float | None = None


@dataclass(frozen=True)
class ResultadoComando:
    """Resultado de uma Manobra Manual (CMD_CHAVE) com ou sem política de reenvio."""

    sucesso: bool
    id_requisicao: int
    acao: str
    tentativas: int
    rtt_udp_est_chave_ms: float | None
    estado_recebido: EstadoChaveRecebido | None
    motivo_falha: str | None = None


@dataclass(frozen=True)
class ResultadoRajadaTrip:
    """Resultado de uma Rajada de Proteção (TRIP INICIO ou FIM)."""

    sucesso: bool
    id_evento: int
    estado_trip: str
    pacotes_enviados: int
    timestamps_envio_iso: list[str]
    intervalos_reais_ms: list[float]
    rtt_udp_est_chave_ms: float | None
    estado_recebido: EstadoChaveRecebido | None
    confirmacoes_extras_na_rajada: int = 0
    motivo_falha: str | None = None


@dataclass
class EstatisticasRede:
    """Contadores acumulados da sessão UDP."""

    pacotes_validos: int = 0
    confirmacoes: int = 0
    batimentos: int = 0
    pacotes_outra_chave: int = 0
    pacotes_invalidos: int = 0
    deltas_batimento_ms: list[float] = field(default_factory=list)
    ultimo_estado: EstadoChaveRecebido | None = None


@dataclass
class _PendenciaConfirmacao:
    enviado_ns: int
    predicado: Callable[[EstadoChaveRecebido], bool]
    evento: threading.Event = field(default_factory=threading.Event)
    resposta: EstadoChaveRecebido | None = None
    rtt_ms: float | None = None


class ClienteUDP:
    """Emulador de rede dos Módulos 2 e 3 (UDP 5006 TX / UDP 5002 RX)."""

    def __init__(self, config: ConfigSimulador) -> None:
        self.config = config
        self._sock_tx: socket.socket | None = None
        self._sock_rx: socket.socket | None = None
        self._thread_rx: threading.Thread | None = None
        self._parar = threading.Event()
        self._lock = threading.Lock()

        self._pendencia: _PendenciaConfirmacao | None = None
        self._ultimo_batimento_ns: int | None = None
        self._janela_silenciosa_quebrada = False
        self._callbacks: list[Callable[[EventoEstadoRecebido], None]] = []

        self._prox_id_requisicao = 1
        self._prox_id_evento = 1
        self._id_evento_ativo: int | None = None

        self.estatisticas = EstatisticasRede()

    def __enter__(self) -> ClienteUDP:
        self.abrir()
        return self

    def __exit__(self, *_: object) -> None:
        self.fechar()

    def abrir(self) -> None:
        """Abre os sockets UDP (envio 5006 e escuta 5002) e inicia a thread receptora."""
        if self._sock_tx is not None:
            return

        sock_tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock_tx.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

        sock_rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock_rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock_rx.settimeout(0.05)
        try:
            sock_rx.bind((self.config.rede.ip_escuta, self.config.rede.porta_rx))
        except OSError as exc:
            sock_tx.close()
            sock_rx.close()
            raise OSError(
                f"Não foi possível escutar UDP em "
                f"{self.config.rede.ip_escuta}:{self.config.rede.porta_rx}: {exc}"
            ) from exc

        self._sock_tx = sock_tx
        self._sock_rx = sock_rx
        self._parar.clear()
        self._thread_rx = threading.Thread(
            target=self._loop_recepcao,
            name="m6-sim-udp-rx",
            daemon=True,
        )
        self._thread_rx.start()

    def fechar(self) -> None:
        """Encerra a thread receptora e fecha os sockets UDP."""
        self._parar.set()
        if self._thread_rx is not None:
            self._thread_rx.join(timeout=1.0)
            self._thread_rx = None
        if self._sock_rx is not None:
            self._sock_rx.close()
            self._sock_rx = None
        if self._sock_tx is not None:
            self._sock_tx.close()
            self._sock_tx = None

    def registrar_callback(self, callback: Callable[[EventoEstadoRecebido], None]) -> None:
        """Adiciona observador chamado a cada EST_CHAVE válido da chave configurada."""
        with self._lock:
            self._callbacks.append(callback)

    def remover_callback(self, callback: Callable[[EventoEstadoRecebido], None]) -> None:
        with self._lock:
            if callback in self._callbacks:
                self._callbacks.remove(callback)

    def proximo_id_requisicao(self) -> int:
        with self._lock:
            atual = self._prox_id_requisicao
            self._prox_id_requisicao += 1
            return atual

    def proximo_id_evento(self) -> int:
        with self._lock:
            atual = self._prox_id_evento
            self._prox_id_evento += 1
            return atual

    @property
    def id_evento_ativo(self) -> int | None:
        with self._lock:
            return self._id_evento_ativo

    def enviar_bytes_brutos(self, dados: bytes) -> int:
        """Envia bytes arbitrários na porta UDP de destino e retorna o instante em ns."""
        if self._sock_tx is None:
            raise RuntimeError("ClienteUDP não está aberto.")
        enviado_ns = time.perf_counter_ns()
        self._sock_tx.sendto(dados, self.config.rede.endereco_envio)
        return enviado_ns

    def aguardar_longe_do_batimento(self, margem_ms: float = 120.0) -> None:
        """Aguarda fora da borda iminente do batimento periódico (ADR 0002)."""
        with self._lock:
            ultimo_ns = self._ultimo_batimento_ns
        if ultimo_ns is None:
            return
        nominal_ms = self.config.temporizacao.heartbeat_nominal_ms
        decorrido_ms = (time.perf_counter_ns() - ultimo_ns) / 1_000_000
        fase_ms = decorrido_ms % nominal_ms
        if fase_ms >= (nominal_ms - margem_ms) or fase_ms <= 25.0:
            espera_ms = (
                (nominal_ms - fase_ms) + 60.0 if fase_ms >= (nominal_ms - margem_ms) else 60.0
            )
            esperar_preciso_ns(time.perf_counter_ns() + int(espera_ms * 1_000_000))

    def enviar_cmd_chave_unico(
        self,
        acao: str,
        *,
        id_requisicao: int | None = None,
        timeout_ms: float | None = None,
        sincronizar_fora_batimento: bool = False,
    ) -> ResultadoComando:
        """Envia uma única Manobra Manual (CMD_CHAVE) e aguarda Confirmação (ACK)."""
        id_req = self.proximo_id_requisicao() if id_requisicao is None else id_requisicao
        if sincronizar_fora_batimento:
            self.aguardar_longe_do_batimento()

        payload = serializar_pacote(
            montar_cmd_chave(
                id_chave=self.config.dispositivo.id_chave,
                acao=acao,
                id_requisicao=id_req,
                origem=self.config.protocolo.origem_m3,
            )
        )
        limite_s = (
            self.config.temporizacao.timeout_ack_ms if timeout_ms is None else timeout_ms
        ) / 1000.0

        pendencia = _PendenciaConfirmacao(
            enviado_ns=time.perf_counter_ns(),
            predicado=lambda est: est.id_requisicao == id_req,
        )
        with self._lock:
            self._pendencia = pendencia
            self._janela_silenciosa_quebrada = True

        try:
            pendencia.enviado_ns = self.enviar_bytes_brutos(payload)
            confirmado = pendencia.evento.wait(timeout=limite_s)
        finally:
            with self._lock:
                if self._pendencia is pendencia:
                    self._pendencia = None

        if confirmado and pendencia.resposta is not None:
            return ResultadoComando(
                sucesso=True,
                id_requisicao=id_req,
                acao=acao,
                tentativas=1,
                rtt_udp_est_chave_ms=pendencia.rtt_ms,
                estado_recebido=pendencia.resposta,
            )
        return ResultadoComando(
            sucesso=False,
            id_requisicao=id_req,
            acao=acao,
            tentativas=1,
            rtt_udp_est_chave_ms=None,
            estado_recebido=None,
            motivo_falha=f"Sem confirmação EST_CHAVE em {limite_s * 1000:.0f} ms.",
        )

    def enviar_cmd_chave_com_reenvio(
        self,
        acao: str,
        *,
        id_requisicao: int | None = None,
    ) -> ResultadoComando:
        """Envia CMD_CHAVE com política do Módulo 3 (até N tentativas espaçadas)."""
        id_req = self.proximo_id_requisicao() if id_requisicao is None else id_requisicao
        max_tentativas = self.config.temporizacao.reenvios_m3_max
        intervalo_ms = self.config.temporizacao.intervalo_reenvio_m3_ms

        for tentativa in range(1, max_tentativas + 1):
            resultado = self.enviar_cmd_chave_unico(
                acao,
                id_requisicao=id_req,
                timeout_ms=intervalo_ms,
            )
            if resultado.sucesso:
                return ResultadoComando(
                    sucesso=True,
                    id_requisicao=id_req,
                    acao=acao,
                    tentativas=tentativa,
                    rtt_udp_est_chave_ms=resultado.rtt_udp_est_chave_ms,
                    estado_recebido=resultado.estado_recebido,
                )

        return ResultadoComando(
            sucesso=False,
            id_requisicao=id_req,
            acao=acao,
            tentativas=max_tentativas,
            rtt_udp_est_chave_ms=None,
            estado_recebido=None,
            motivo_falha=(
                f"Sem confirmação EST_CHAVE após {max_tentativas} tentativa(s) "
                f"a cada {intervalo_ms:.0f} ms."
            ),
        )

    def enviar_rajada_trip(
        self,
        estado_trip: str,
        *,
        id_evento: int | None = None,
        quantidade_pacotes: int | None = None,
        aguardar_confirmacao: bool = True,
    ) -> ResultadoRajadaTrip:
        """Envia Rajada de Proteção (TRIP INICIO ou FIM) com temporização precisa."""
        if estado_trip == "INICIO":
            ev_id = self.proximo_id_evento() if id_evento is None else id_evento
            with self._lock:
                self._id_evento_ativo = ev_id
            qtd = (
                self.config.temporizacao.pacotes_rajada_trip_inicio
                if quantidade_pacotes is None
                else quantidade_pacotes
            )

            def predicado(est: EstadoChaveRecebido) -> bool:
                return est.estado == "ABERTA" and est.bloqueada_trip is True
        elif estado_trip == "FIM":
            with self._lock:
                ev_id = (
                    id_evento
                    if id_evento is not None
                    else (self._id_evento_ativo or self.proximo_id_evento())
                )
            qtd = (
                self.config.temporizacao.pacotes_rajada_trip_fim
                if quantidade_pacotes is None
                else quantidade_pacotes
            )

            def predicado(est: EstadoChaveRecebido) -> bool:
                return est.estado == "ABERTA" and est.bloqueada_trip is False
        else:
            raise ValueError(f"Estado de TRIP inválido: '{estado_trip}'.")

        pacote_dict = montar_trip(
            id_evento=ev_id,
            id_mu=self.config.dispositivo.id_mu,
            estado=estado_trip,
            tipo=self.config.protocolo.tipo_trip,
            funcao=self.config.protocolo.funcao_protecao,
            fases=self.config.protocolo.fases_padrao,
            corrente=self.config.protocolo.corrente_falta_a,
        )
        dados = serializar_pacote(pacote_dict)

        intervalo_ns = int(self.config.temporizacao.intervalo_rajada_ms * 1_000_000)
        pendencia: _PendenciaConfirmacao | None = None
        if aguardar_confirmacao:
            pendencia = _PendenciaConfirmacao(
                enviado_ns=time.perf_counter_ns(),
                predicado=predicado,
            )
            with self._lock:
                self._pendencia = pendencia
                self._janela_silenciosa_quebrada = True

        timestamps_ns: list[int] = []
        timestamps_iso: list[str] = []
        base_ns = time.perf_counter_ns()

        try:
            for indice in range(qtd):
                if indice > 0 and intervalo_ns > 0:
                    esperar_preciso_ns(base_ns + indice * intervalo_ns)
                instante_ns = self.enviar_bytes_brutos(dados)
                if indice == 0:
                    base_ns = instante_ns
                    if pendencia is not None:
                        pendencia.enviado_ns = instante_ns
                timestamps_ns.append(instante_ns)
                timestamps_iso.append(agora_iso())

            confirmado = False
            if pendencia is not None:
                confirmado = pendencia.evento.wait(
                    timeout=self.config.temporizacao.timeout_ack_ms / 1000.0
                )
        finally:
            with self._lock:
                if pendencia is not None and self._pendencia is pendencia:
                    self._pendencia = None

        intervalos_reais_ms = [
            (timestamps_ns[i] - timestamps_ns[i - 1]) / 1_000_000
            for i in range(1, len(timestamps_ns))
        ]

        if not aguardar_confirmacao:
            return ResultadoRajadaTrip(
                sucesso=True,
                id_evento=ev_id,
                estado_trip=estado_trip,
                pacotes_enviados=qtd,
                timestamps_envio_iso=timestamps_iso,
                intervalos_reais_ms=intervalos_reais_ms,
                rtt_udp_est_chave_ms=None,
                estado_recebido=None,
            )

        if confirmado and pendencia is not None and pendencia.resposta is not None:
            if estado_trip == "FIM":
                with self._lock:
                    self._id_evento_ativo = None
            return ResultadoRajadaTrip(
                sucesso=True,
                id_evento=ev_id,
                estado_trip=estado_trip,
                pacotes_enviados=qtd,
                timestamps_envio_iso=timestamps_iso,
                intervalos_reais_ms=intervalos_reais_ms,
                rtt_udp_est_chave_ms=pendencia.rtt_ms,
                estado_recebido=pendencia.resposta,
            )

        return ResultadoRajadaTrip(
            sucesso=False,
            id_evento=ev_id,
            estado_trip=estado_trip,
            pacotes_enviados=qtd,
            timestamps_envio_iso=timestamps_iso,
            intervalos_reais_ms=intervalos_reais_ms,
            rtt_udp_est_chave_ms=None,
            estado_recebido=None,
            motivo_falha=(
                f"Sem confirmação EST_CHAVE coerente para TRIP ({estado_trip}) "
                f"em {self.config.temporizacao.timeout_ack_ms:.0f} ms."
            ),
        )

    def aguardar_estado(
        self,
        predicado: Callable[[EstadoChaveRecebido], bool],
        *,
        timeout_s: float,
    ) -> EstadoChaveRecebido | None:
        """Bloqueia até receber um EST_CHAVE que satisfaça `predicado` ou esgotar o prazo."""
        encontrado = threading.Event()
        capturado: list[EstadoChaveRecebido] = []

        def _obs(ev: EventoEstadoRecebido) -> None:
            if not encontrado.is_set() and predicado(ev.pacote):
                capturado.append(ev.pacote)
                encontrado.set()

        self.registrar_callback(_obs)
        try:
            if encontrado.wait(timeout=timeout_s):
                return capturado[0]
            return None
        finally:
            self.remover_callback(_obs)

    def coletar_batimentos(
        self,
        duracao_s: float,
        *,
        ao_receber: Callable[[EventoEstadoRecebido], None] | None = None,
    ) -> list[EventoEstadoRecebido]:
        """Coleta batimentos em janela silenciosa por `duracao_s` segundos."""
        coletados: list[EventoEstadoRecebido] = []

        def _obs(ev: EventoEstadoRecebido) -> None:
            if ev.classificacao == "BATIMENTO":
                coletados.append(ev)
                if ao_receber is not None:
                    ao_receber(ev)

        with self._lock:
            self._janela_silenciosa_quebrada = True

        self.registrar_callback(_obs)
        fim = time.monotonic() + duracao_s
        try:
            while time.monotonic() < fim:
                restante = fim - time.monotonic()
                time.sleep(min(0.1, max(0.0, restante)))
        finally:
            self.remover_callback(_obs)
        return coletados

    def _loop_recepcao(self) -> None:
        assert self._sock_rx is not None
        while not self._parar.is_set():
            try:
                dados, (ip_origem, porta_origem) = self._sock_rx.recvfrom(4096)
            except TimeoutError:
                continue
            except OSError:
                break

            recebido_ns = time.perf_counter_ns()
            recebido_iso = agora_iso()
            pacote, erro = validar_est_chave(
                dados,
                ip_origem=ip_origem,
                porta_origem=porta_origem,
                recebido_ns=recebido_ns,
                recebido_iso=recebido_iso,
            )

            if erro is not None or pacote is None:
                with self._lock:
                    self.estatisticas.pacotes_invalidos += 1
                continue

            if pacote.id_chave != self.config.dispositivo.id_chave:
                with self._lock:
                    self.estatisticas.pacotes_outra_chave += 1
                continue

            evento = self._processar_pacote_local(pacote)
            with self._lock:
                callbacks = list(self._callbacks)
            for callback in callbacks:
                try:
                    callback(evento)
                except Exception:
                    continue

    def _processar_pacote_local(self, pacote: EstadoChaveRecebido) -> EventoEstadoRecebido:
        with self._lock:
            self.estatisticas.pacotes_validos += 1
            self.estatisticas.ultimo_estado = pacote

            pendencia = self._pendencia
            if (
                pendencia is not None
                and not pendencia.evento.is_set()
                and pendencia.predicado(pacote)
            ):
                rtt_ms = (pacote.recebido_ns - pendencia.enviado_ns) / 1_000_000
                pendencia.resposta = pacote
                pendencia.rtt_ms = rtt_ms
                pendencia.evento.set()
                self._pendencia = None
                self._janela_silenciosa_quebrada = True
                self.estatisticas.confirmacoes += 1
                return EventoEstadoRecebido(
                    pacote=pacote,
                    classificacao="CONFIRMACAO",
                    rtt_udp_est_chave_ms=rtt_ms,
                )

            delta_ms: float | None = None
            if self._ultimo_batimento_ns is not None and not self._janela_silenciosa_quebrada:
                delta_ms = (pacote.recebido_ns - self._ultimo_batimento_ns) / 1_000_000
                self.estatisticas.deltas_batimento_ms.append(delta_ms)

            self._ultimo_batimento_ns = pacote.recebido_ns
            self._janela_silenciosa_quebrada = False
            self.estatisticas.batimentos += 1
            return EventoEstadoRecebido(
                pacote=pacote,
                classificacao="BATIMENTO",
                delta_batimento_ms=delta_ms,
            )
