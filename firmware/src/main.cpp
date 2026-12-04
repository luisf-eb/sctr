#include <Arduino.h>
#include <WiFi.h>
#include <ctype.h>
#include <driver/gpio.h>
#include <errno.h>
#include <esp_timer.h>
#include <esp_wifi.h>
#include <lwip/sockets.h>
#include <string.h>

#include "config.h"
#include "fsm.h"
#include "protocol.h"
#include "types.h"

namespace {

EstadoCompartilhado g_estado;
SemaphoreHandle_t g_mutexEstado = nullptr;
QueueHandle_t g_filaCmd = nullptr;
QueueHandle_t g_filaAck = nullptr;
volatile bool g_emErro = false;

struct PedidoAck {
  EstadoFisico estadoChave;
  bool bloqueadaTrip;
  uint32_t ultimoIdReq;
};

// Sockets BSD lwIP separados evitam polling (WiFiUDP) e contenção entre Core 1 e Core 0.
int g_sockRx = -1;
int g_sockTxAck = -1;
int g_sockTxSup = -1;
struct sockaddr_in g_destBroadcast = {};

inline void rele_escrever(bool fechar) {
  gpio_set_level(static_cast<gpio_num_t>(PIN_RELE), fechar ? 1 : 0);
}

inline void pino_teste_escrever(bool alto) {
  gpio_set_level(static_cast<gpio_num_t>(PIN_TESTE), alto ? 1 : 0);
}

void gpio_inicializar_fail_safe() {
  pinMode(PIN_RELE, OUTPUT);
  rele_escrever(false);  // Fail-safe imediato em ABERTA (T01)

  pinMode(PIN_TESTE, OUTPUT);
  pino_teste_escrever(false);

  pinMode(PIN_LED_FECHADA, OUTPUT);
  digitalWrite(PIN_LED_FECHADA, LOW);

  pinMode(PIN_LED_TRIP, OUTPUT);
  digitalWrite(PIN_LED_TRIP, LOW);

  pinMode(PIN_LED_WIFI, OUTPUT);
  digitalWrite(PIN_LED_WIFI, LOW);

  pinMode(PIN_BTN_RESET, INPUT_PULLUP);
}

#ifndef FAULT_INJECT_BOOT_SOCKET
void udp_fechar_sockets() {
  if (g_sockRx >= 0) {
    close(g_sockRx);
    g_sockRx = -1;
  }
  if (g_sockTxAck >= 0) {
    close(g_sockTxAck);
    g_sockTxAck = -1;
  }
  if (g_sockTxSup >= 0) {
    close(g_sockTxSup);
    g_sockTxSup = -1;
  }
}
#endif

// Cria 1 socket RX bloqueante na porta 5006 e 2 sockets TX broadcast para a porta 5002.
bool udp_iniciar_sockets(const IPAddress& ip, const IPAddress& mask) {
#ifdef FAULT_INJECT_BOOT_SOCKET
  (void)ip;
  (void)mask;
  return false;
#else
  g_sockRx = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
  if (g_sockRx < 0) {
    return false;
  }

  int reuse = 1;
  setsockopt(g_sockRx, SOL_SOCKET, SO_REUSEADDR, &reuse, sizeof(reuse));

  struct timeval tv = {};
  tv.tv_sec = RX_SOCKET_TIMEOUT_MS / 1000;
  tv.tv_usec = (RX_SOCKET_TIMEOUT_MS % 1000) * 1000;
  setsockopt(g_sockRx, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

  struct sockaddr_in addrRx = {};
  addrRx.sin_family = AF_INET;
  addrRx.sin_port = htons(UDP_PORT_RX);
  addrRx.sin_addr.s_addr = htonl(INADDR_ANY);
  if (bind(g_sockRx, reinterpret_cast<struct sockaddr*>(&addrRx), sizeof(addrRx)) < 0) {
    udp_fechar_sockets();
    return false;
  }

  int bcastEnable = 1;
  g_sockTxAck = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
  g_sockTxSup = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
  if (g_sockTxAck < 0 || g_sockTxSup < 0 ||
      setsockopt(g_sockTxAck, SOL_SOCKET, SO_BROADCAST, &bcastEnable, sizeof(bcastEnable)) < 0 ||
      setsockopt(g_sockTxSup, SOL_SOCKET, SO_BROADCAST, &bcastEnable, sizeof(bcastEnable)) < 0) {
    udp_fechar_sockets();
    return false;
  }

  memset(&g_destBroadcast, 0, sizeof(g_destBroadcast));
  g_destBroadcast.sin_family = AF_INET;
  g_destBroadcast.sin_port = htons(UDP_PORT_TX);

#if USE_LIMITED_BROADCAST
  g_destBroadcast.sin_addr.s_addr = htonl(INADDR_BROADCAST);
#else
  const uint8_t bcastOctets[4] = {
      static_cast<uint8_t>((ip[0] & mask[0]) | (~mask[0] & 0xFF)),
      static_cast<uint8_t>((ip[1] & mask[1]) | (~mask[1] & 0xFF)),
      static_cast<uint8_t>((ip[2] & mask[2]) | (~mask[2] & 0xFF)),
      static_cast<uint8_t>((ip[3] & mask[3]) | (~mask[3] & 0xFF)),
  };
  memcpy(&g_destBroadcast.sin_addr.s_addr, bcastOctets, 4);
#endif

  return true;
#endif
}

bool udp_enviar_est_chave(
    int sock,
    char* txBuf,
    size_t txBufSize,
    EstadoFisico estadoChave,
    bool bloqueadaTrip,
    uint32_t ultimoIdReq) {
  if (sock < 0) {
    return false;
  }
  const int len = protocol_formatar_est_chave(
      txBuf, txBufSize, estadoChave, bloqueadaTrip, ultimoIdReq, millis());
  if (len <= 0) {
    return false;
  }
  const ssize_t sent = sendto(
      sock,
      txBuf,
      static_cast<size_t>(len),
      0,
      reinterpret_cast<const struct sockaddr*>(&g_destBroadcast),
      sizeof(g_destBroadcast));
  return sent == len;
}

bool wifi_iniciar_sta(const IPAddress& ip, const IPAddress& gw, const IPAddress& mask) {
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(false);
  WiFi.config(ip, gw, mask);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  WiFi.setSleep(false);
  esp_wifi_set_ps(WIFI_PS_NONE);

  const uint32_t inicioMs = millis();
  bool ledWifi = false;
  while (WiFi.status() != WL_CONNECTED && (millis() - inicioMs) < WIFI_BOOT_WAIT_MS) {
    ledWifi = !ledWifi;
    digitalWrite(PIN_LED_WIFI, ledWifi ? HIGH : LOW);
    delay(250);
  }

  const bool conectado = (WiFi.status() == WL_CONNECTED);
  if (conectado) {
    WiFi.setSleep(false);
    esp_wifi_set_ps(WIFI_PS_NONE);
  }
  digitalWrite(PIN_LED_WIFI, conectado ? HIGH : LOW);
  return conectado;
}

void serial_imprimir_stats(const EstadoCompartilhado& snap) {
  const MetricasRT& m = snap.metricas;
  const IPAddress ipAtual = WiFi.localIP();
  const IPAddress bcastAddr(
      reinterpret_cast<const uint8_t*>(&g_destBroadcast.sin_addr.s_addr));

  Serial.printf(
      "[STATS] op=%s chave=%s bloq=%d wifi=%d ip=%u.%u.%u.%u bcast=%u.%u.%u.%u "
      "idReq=%lu ev=%lu tr=%s\n",
      nome_estado_operacional(snap.estadoOp),
      nome_estado_fisico(snap.estadoChave),
      snap.bloqueadaTrip ? 1 : 0,
      snap.wifiConectado ? 1 : 0,
      ipAtual[0], ipAtual[1], ipAtual[2], ipAtual[3],
      bcastAddr[0], bcastAddr[1], bcastAddr[2], bcastAddr[3],
      static_cast<unsigned long>(snap.ultimoIdReq),
      static_cast<unsigned long>(snap.idEventoAtivo),
      snap.ultimaTransicao != nullptr ? snap.ultimaTransicao : "-");

  Serial.printf(
      "[WCET_US] T_RX=%lu T_AT_CRIT=%lu T_AT_TOT=%lu T_M6_INT=%lu T_SUP=%lu\n",
      static_cast<unsigned long>(m.wcetRxUs),
      static_cast<unsigned long>(m.wcetAtuacaoCritUs),
      static_cast<unsigned long>(m.wcetAtuacaoTotalUs),
      static_cast<unsigned long>(m.wcetIntTotalUs),
      static_cast<unsigned long>(m.wcetSupUs));

  Serial.printf(
      "[CONT] trips=%lu cmds=%lu rej=%lu desc=%lu ign=%lu trans=%lu hb=%lu\n",
      static_cast<unsigned long>(m.totalTrips),
      static_cast<unsigned long>(m.totalCmds),
      static_cast<unsigned long>(m.totalRejeicoes),
      static_cast<unsigned long>(m.totalDescartes),
      static_cast<unsigned long>(m.totalIgnorados),
      static_cast<unsigned long>(m.totalTransicoes),
      static_cast<unsigned long>(m.totalHeartbeats));

  if (snap.causaErro != nullptr) {
    Serial.printf("[ERRO] causa=%s\n", snap.causaErro);
  }
}

void serial_executar_comando(char* linha, bool apenasModoErro) {
  // Normaliza para maiúsculas e remove espaços nas pontas.
  while (*linha == ' ' || *linha == '\t') {
    linha++;
  }
  size_t len = strlen(linha);
  while (len > 0 && (linha[len - 1] == ' ' || linha[len - 1] == '\t')) {
    linha[--len] = '\0';
  }
  if (len == 0) {
    return;
  }
  for (size_t i = 0; i < len; i++) {
    linha[i] = static_cast<char>(toupper(static_cast<unsigned char>(linha[i])));
  }

  if (strcmp(linha, "REBOOT") == 0) {
    Serial.println("[SYS] Reiniciando microcontrolador (T14)...");
    Serial.flush();
    ESP.restart();
    return;
  }

  if (strcmp(linha, "STATS") == 0 || strcmp(linha, "S") == 0) {
    EstadoCompartilhado snap;
    if (g_mutexEstado != nullptr &&
        xSemaphoreTake(g_mutexEstado, pdMS_TO_TICKS(10)) == pdTRUE) {
      snap = g_estado;
      xSemaphoreGive(g_mutexEstado);
    } else {
      snap = g_estado;
    }
    serial_imprimir_stats(snap);
    return;
  }

  if (apenasModoErro) {
    Serial.println("[ERRO] Em modo ERRO: use STATS ou REBOOT (T14).");
    return;
  }

  if (strcmp(linha, "RESET") == 0 || strcmp(linha, "R") == 0) {
    EventoCmd ev = {TipoEvento::RESET_LOCAL, 0, 0, 0};
    xQueueSendToBack(g_filaCmd, &ev, 0);
    Serial.println("[CMD] Reset local enfileirado (T12 se BLOQUEADA_TRIP).");
    return;
  }

  if (strcmp(linha, "ZERO") == 0 || strcmp(linha, "Z") == 0) {
    if (xSemaphoreTake(g_mutexEstado, pdMS_TO_TICKS(10)) == pdTRUE) {
      g_estado.metricas.wcetRxUs = 0;
      g_estado.metricas.wcetAtuacaoCritUs = 0;
      g_estado.metricas.wcetAtuacaoTotalUs = 0;
      g_estado.metricas.wcetIntTotalUs = 0;
      g_estado.metricas.wcetSupUs = 0;
      xSemaphoreGive(g_mutexEstado);
      Serial.println("[WCET] Maximos de WCET zerados.");
    }
    return;
  }

  if (strcmp(linha, "FAULT") == 0) {
    EventoCmd ev = {TipoEvento::FALHA_CRITICA, 0, 0, 0};
    xQueueSendToFront(g_filaCmd, &ev, 0);
    Serial.println("[CMD] Injetando falha critica interna (T13 -> ERRO).");
    return;
  }

  if (strcmp(linha, "HELP") == 0 || strcmp(linha, "?") == 0) {
    Serial.println("[HELP] Comandos: RESET(R) | STATS(S) | ZERO(Z) | FAULT | REBOOT");
    return;
  }

  Serial.printf("[CMD] Comando desconhecido: '%s' (digite HELP)\n", linha);
}

void serial_ler_entrada(char* buf, size_t bufSize, size_t& len, bool apenasModoErro) {
  while (Serial.available() > 0) {
    const int c = Serial.read();
    if (c < 0) {
      break;
    }
    if (c == '\n' || c == '\r') {
      if (len > 0) {
        buf[len] = '\0';
        serial_executar_comando(buf, apenasModoErro);
        len = 0;
      }
    } else if (len + 1 < bufSize) {
      buf[len++] = static_cast<char>(c);
    }
  }
}

[[noreturn]] void entrar_erro_boot(const char* causa) {
  rele_escrever(false);
  pino_teste_escrever(false);
  digitalWrite(PIN_LED_FECHADA, LOW);
  g_emErro = true;
  fsm_entrar_erro(g_estado, causa, true);

  Serial.printf("[ERRO] T02 falha critica na inicializacao (%s). Rele em LOW.\n", causa);
  Serial.println("[ERRO] Digite STATS ou REBOOT (T14) na serial, ou pressione EN/RESET.");

  char serialBuf[32];
  size_t serialLen = 0;
  bool ledOn = false;
  while (true) {
    ledOn = !ledOn;
    digitalWrite(PIN_LED_TRIP, ledOn ? HIGH : LOW);
    serial_ler_entrada(serialBuf, sizeof(serialBuf), serialLen, true);
    delay(200);
  }
}

// ============================================================================
// TASK T_RX (Core 1, Prio 18) — Recepção UDP 5006, validação estática e fila
// ============================================================================
void task_rx(void* /*pvParams*/) {
  // +1 byte permite detectar explicitamente datagramas > 512 B (T-06).
  static uint8_t rxBuf[RX_BUF_MAX_BYTES + 1];

  while (true) {
    if (g_emErro) {
      vTaskDelay(pdMS_TO_TICKS(200));
      continue;
    }

    const ssize_t n = recvfrom(g_sockRx, rxBuf, sizeof(rxBuf), 0, nullptr, nullptr);
    if (n < 0) {
      const int err = errno;
      if (err == EAGAIN || err == EWOULDBLOCK || err == EINTR || err == ENOMEM) {
        continue;
      }
      EventoCmd evFalha = {TipoEvento::FALHA_CRITICA, 0, 0, 0};
      xQueueSendToFront(g_filaCmd, &evFalha, 0);
      vTaskDelay(pdMS_TO_TICKS(100));
      continue;
    }

    const int64_t tRxUs = esp_timer_get_time();
    pino_teste_escrever(true);

    if (n == 0 || static_cast<size_t>(n) > RX_BUF_MAX_BYTES) {
      pino_teste_escrever(false);
      const uint32_t dtRxUs = static_cast<uint32_t>(esp_timer_get_time() - tRxUs);
      if (xSemaphoreTake(g_mutexEstado, portMAX_DELAY) == pdTRUE) {
        g_estado.metricas.totalDescartes++;
        if (dtRxUs > g_estado.metricas.wcetRxUs) {
          g_estado.metricas.wcetRxUs = dtRxUs;
        }
        xSemaphoreGive(g_mutexEstado);
      }
      continue;
    }

    EventoCmd ev = {};
    const ResultadoParse parse =
        protocol_decodificar_pacote(rxBuf, static_cast<size_t>(n), tRxUs, ev);

    // Mede C_RX antes de enfileirar para não somar a preempção de T_ATUACAO (prio 20).
    const uint32_t dtRxUs = static_cast<uint32_t>(esp_timer_get_time() - tRxUs);

    if (parse != ResultadoParse::VALIDO) {
      pino_teste_escrever(false);
      if (xSemaphoreTake(g_mutexEstado, portMAX_DELAY) == pdTRUE) {
        if (parse == ResultadoParse::INVALIDO) {
          g_estado.metricas.totalDescartes++;
        } else {
          g_estado.metricas.totalIgnorados++;
        }
        if (dtRxUs > g_estado.metricas.wcetRxUs) {
          g_estado.metricas.wcetRxUs = dtRxUs;
        }
        xSemaphoreGive(g_mutexEstado);
      }
      continue;
    }

    if (xSemaphoreTake(g_mutexEstado, portMAX_DELAY) == pdTRUE) {
      if (dtRxUs > g_estado.metricas.wcetRxUs) {
        g_estado.metricas.wcetRxUs = dtRxUs;
      }
      xSemaphoreGive(g_mutexEstado);
    }

    BaseType_t enfileirado = pdFALSE;
    if (ev.tipo == TipoEvento::TRIP_INICIO || ev.tipo == TipoEvento::TRIP_FIM) {
      enfileirado = xQueueSendToFront(g_filaCmd, &ev, 0);
      if (enfileirado != pdTRUE) {
        // Nunca descarta TRIP: remove o item mais antigo se a fila estiver cheia.
        EventoCmd descartado = {};
        xQueueReceive(g_filaCmd, &descartado, 0);
        enfileirado = xQueueSendToFront(g_filaCmd, &ev, 0);
      }
    } else {
      enfileirado = xQueueSendToBack(g_filaCmd, &ev, 0);
    }

    if (enfileirado != pdTRUE) {
      pino_teste_escrever(false);
    }
  }
}

// ============================================================================
// TASK T_ATUACAO (Core 1, Prio 20) — Máquina de Estados, Relé e fila de ACK
// ============================================================================
void task_atuacao(void* /*pvParams*/) {
  while (true) {
    EventoCmd ev = {};
    if (xQueueReceive(g_filaCmd, &ev, portMAX_DELAY) != pdTRUE) {
      continue;
    }

    const int64_t tStartUs = esp_timer_get_time();

    if (xSemaphoreTake(g_mutexEstado, portMAX_DELAY) == pdTRUE) {
      const ResultadoFsm res = fsm_processar_evento(g_estado, ev);

      // Comutação física do relé ocorre ANTES de enfileirar qualquer confirmação UDP.
      if (res.alterarRele) {
        rele_escrever(res.nivelReleHigh);
      }
      if (g_estado.estadoOp == EstadoOperacional::ERRO) {
        g_emErro = true;
      }

      pino_teste_escrever(false);

      const int64_t tAtuadoUs = esp_timer_get_time();
      const uint32_t dtCritUs = static_cast<uint32_t>(tAtuadoUs - tStartUs);
      if (dtCritUs > g_estado.metricas.wcetAtuacaoCritUs) {
        g_estado.metricas.wcetAtuacaoCritUs = dtCritUs;
      }
      if (ev.tRxUs > 0 && tAtuadoUs >= ev.tRxUs) {
        const uint32_t dtIntUs = static_cast<uint32_t>(tAtuadoUs - ev.tRxUs);
        if (dtIntUs > g_estado.metricas.wcetIntTotalUs) {
          g_estado.metricas.wcetIntTotalUs = dtIntUs;
        }
      }

      // Enfileira o ACK de forma não bloqueante para T_TX_ACK (Core 0), isolando
      // o Core 1 de qualquer espera na pilha lwIP durante sendto().
      if (res.enviarAck && g_estado.wifiConectado) {
        PedidoAck ped = {
            g_estado.estadoChave,
            g_estado.bloqueadaTrip,
            g_estado.ultimoIdReq,
        };
        if (xQueueSendToBack(g_filaAck, &ped, 0) != pdTRUE) {
          PedidoAck antigo = {};
          xQueueReceive(g_filaAck, &antigo, 0);
          xQueueSendToBack(g_filaAck, &ped, 0);
        }
      }

      const uint32_t dtTotalUs = static_cast<uint32_t>(esp_timer_get_time() - tStartUs);
      if (dtTotalUs > g_estado.metricas.wcetAtuacaoTotalUs) {
        g_estado.metricas.wcetAtuacaoTotalUs = dtTotalUs;
      }

      xSemaphoreGive(g_mutexEstado);
    }
  }
}

// ============================================================================
// TASK T_TX_ACK (Core 0, Prio 15) — Despacho assíncrono de EST_CHAVE (ACK)
// ============================================================================
void task_tx_ack(void* /*pvParams*/) {
  static char txBufAck[TX_BUF_MAX_BYTES];

  while (true) {
    PedidoAck ped = {};
    if (xQueueReceive(g_filaAck, &ped, portMAX_DELAY) != pdTRUE) {
      continue;
    }
    udp_enviar_est_chave(
        g_sockTxAck,
        txBufAck,
        sizeof(txBufAck),
        ped.estadoChave,
        ped.bloqueadaTrip,
        ped.ultimoIdReq);
  }
}

// ============================================================================
// TASK T_SUP (Core 0, Prio 5) — Batimento 1 s, Wi-Fi, LEDs, Botão e Serial
// ============================================================================
void task_sup(void* /*pvParams*/) {
  static char txBufSup[TX_BUF_MAX_BYTES];
  static char serialBuf[32];
  size_t serialLen = 0;

  TickType_t xLastWakeTime = xTaskGetTickCount();
  // Inicia pronto para emitir o 1º batimento logo após o boot e a cada 1.000 ms depois.
  uint8_t contCiclos = HEARTBEAT_EVERY_N_CYCLES - 1;
  uint8_t contReconn = 0;
  uint8_t contLedErro = 0;
  uint8_t contLedWifi = 0;
  bool ledErroOn = false;
  bool ledWifiOn = false;
  uint8_t btnLowCount = 0;
  bool btnLatched = false;
  bool prevWifiConectado = (WiFi.status() == WL_CONNECTED);

  while (true) {
    const int64_t tSupStartUs = esp_timer_get_time();

    contCiclos++;
    const bool ehCicloHeartbeat = (contCiclos >= HEARTBEAT_EVERY_N_CYCLES);
    if (ehCicloHeartbeat) {
      contCiclos = 0;
    }

    EstadoCompartilhado snap = {};
    bool imprimirTransicao = false;
    bool enviarHeartbeat = false;

    if (xSemaphoreTake(g_mutexEstado, portMAX_DELAY) == pdTRUE) {
      snap = g_estado;
      imprimirTransicao = g_estado.logPendente;
      g_estado.logPendente = false;

      if (ehCicloHeartbeat && g_estado.wifiConectado &&
          g_estado.estadoOp != EstadoOperacional::ERRO &&
          g_estado.estadoOp != EstadoOperacional::INICIALIZACAO) {
        enviarHeartbeat = true;
        g_estado.metricas.totalHeartbeats++;
      }
      xSemaphoreGive(g_mutexEstado);
    }

    // 1) Envia batimento no início do ciclo para garantir 1.000 ± 20 ms (ADR 0002 / T-08).
    if (enviarHeartbeat) {
      udp_enviar_est_chave(
          g_sockTxSup,
          txBufSup,
          sizeof(txBufSup),
          snap.estadoChave,
          snap.bloqueadaTrip,
          snap.ultimoIdReq);
    }

    // 2) Supervisão de Wi-Fi (flag ortogonal: preserva estado físico da chave em T-07).
    const bool wifiAgora = (WiFi.status() == WL_CONNECTED);
    if (wifiAgora != prevWifiConectado) {
      if (xSemaphoreTake(g_mutexEstado, pdMS_TO_TICKS(10)) == pdTRUE) {
        g_estado.wifiConectado = wifiAgora;
        xSemaphoreGive(g_mutexEstado);
      }
      prevWifiConectado = wifiAgora;
      if (wifiAgora) {
        WiFi.setSleep(false);
        esp_wifi_set_ps(WIFI_PS_NONE);
        contReconn = 0;
        const IPAddress ipAtual = WiFi.localIP();
        Serial.printf(
            "[WIFI] Conectado: %u.%u.%u.%u (power save OFF)\n",
            ipAtual[0], ipAtual[1], ipAtual[2], ipAtual[3]);
      } else {
        Serial.println("[WIFI] Desconectado — estado fisico do rele preservado.");
      }
    }

    if (!wifiAgora) {
      contReconn++;
      if (contReconn >= WIFI_RECONNECT_EVERY_N_CYCLES) {
        contReconn = 0;
        esp_wifi_connect();
      }
    }

    // 3) Botão físico de Reset local (GPIO32, INPUT_PULLUP, debounce >= 50 ms — T-05).
    if (!g_emErro) {
      const bool pressionado = (digitalRead(PIN_BTN_RESET) == LOW);
      if (pressionado) {
        if (btnLowCount < BTN_DEBOUNCE_SAMPLES) {
          btnLowCount++;
        }
        if (btnLowCount >= BTN_DEBOUNCE_SAMPLES && !btnLatched) {
          btnLatched = true;
          EventoCmd ev = {TipoEvento::RESET_LOCAL, 0, 0, 0};
          xQueueSendToBack(g_filaCmd, &ev, 0);
        }
      } else {
        btnLowCount = 0;
        btnLatched = false;
      }
    }

    // 4) Comandos seriais (115200 baud, sem bloquear Core 1).
    serial_ler_entrada(serialBuf, sizeof(serialBuf), serialLen, g_emErro);

    // 5) LEDs de indicação visual (v1.1).
    digitalWrite(
        PIN_LED_FECHADA, (snap.estadoOp == EstadoOperacional::FECHADA) ? HIGH : LOW);

    if (snap.estadoOp == EstadoOperacional::BLOQUEADA_TRIP) {
      digitalWrite(PIN_LED_TRIP, HIGH);
      contLedErro = 0;
    } else if (snap.estadoOp == EstadoOperacional::ERRO) {
      contLedErro++;
      if (contLedErro >= LED_ERRO_TOGGLE_CYCLES) {
        contLedErro = 0;
        ledErroOn = !ledErroOn;
      }
      digitalWrite(PIN_LED_TRIP, ledErroOn ? HIGH : LOW);
    } else {
      digitalWrite(PIN_LED_TRIP, LOW);
      contLedErro = 0;
      ledErroOn = false;
    }

    if (wifiAgora) {
      digitalWrite(PIN_LED_WIFI, HIGH);
      contLedWifi = 0;
    } else {
      contLedWifi++;
      if (contLedWifi >= LED_WIFI_TOGGLE_CYCLES) {
        contLedWifi = 0;
        ledWifiOn = !ledWifiOn;
      }
      digitalWrite(PIN_LED_WIFI, ledWifiOn ? HIGH : LOW);
    }

    // 6) Log de transição estruturado emitido apenas em T_SUP (Core 0 — Req. 4.5).
    if (imprimirTransicao) {
      Serial.printf(
          "[FSM] tr=%s op=%s chave=%s bloq=%d idReq=%lu ev=%lu intMaxUs=%lu\n",
          snap.ultimaTransicao != nullptr ? snap.ultimaTransicao : "-",
          nome_estado_operacional(snap.estadoOp),
          nome_estado_fisico(snap.estadoChave),
          snap.bloqueadaTrip ? 1 : 0,
          static_cast<unsigned long>(snap.ultimoIdReq),
          static_cast<unsigned long>(snap.idEventoAtivo),
          static_cast<unsigned long>(snap.metricas.wcetIntTotalUs));
    }

    const uint32_t dtSupUs = static_cast<uint32_t>(esp_timer_get_time() - tSupStartUs);
    if (xSemaphoreTake(g_mutexEstado, pdMS_TO_TICKS(5)) == pdTRUE) {
      if (dtSupUs > g_estado.metricas.wcetSupUs) {
        g_estado.metricas.wcetSupUs = dtSupUs;
      }
      xSemaphoreGive(g_mutexEstado);
    }

    vTaskDelayUntil(&xLastWakeTime, pdMS_TO_TICKS(SUP_CYCLE_MS));
  }
}

}  // namespace

void setup() {
  // T01: fail-safe físico antes de qualquer outra inicialização.
  gpio_inicializar_fail_safe();

  Serial.begin(SERIAL_BAUD);
  delay(100);
  Serial.println("\n=== Modulo 6 — Dispositivo Atuador SCTR (ESP-WROOM-32) ===");
  Serial.printf("[BOOT] idMU=%s idChave=%s RX=UDP:%u TX=UDP:%u\n",
                ID_MU_LOCAL, ID_CHAVE_LOCAL, UDP_PORT_RX, UDP_PORT_TX);
#if USANDO_CONFIG_EXEMPLO
  Serial.println("[AVISO] Usando config_local.example.h! Copie para include/config_local.h.");
#endif

  fsm_inicializar(g_estado);

  g_mutexEstado = xSemaphoreCreateMutex();
  g_filaCmd = xQueueCreate(QUEUE_CMD_DEPTH, sizeof(EventoCmd));
  g_filaAck = xQueueCreate(QUEUE_ACK_DEPTH, sizeof(PedidoAck));
  if (g_mutexEstado == nullptr || g_filaCmd == nullptr || g_filaAck == nullptr) {
    entrar_erro_boot("rtos_sync");
  }

  const IPAddress staticIp(STATIC_IP_OCTETS);
  const IPAddress gateway(GATEWAY_IP_OCTETS);
  const IPAddress subnet(SUBNET_MASK_OCTETS);

  g_estado.wifiConectado = wifi_iniciar_sta(staticIp, gateway, subnet);
  if (!udp_iniciar_sockets(staticIp, subnet)) {
    entrar_erro_boot("udp_socket");
  }

  // T03: recursos RTOS e sockets prontos -> entra em ABERTA (fail-safe).
  fsm_concluir_inicializacao(g_estado);

  const BaseType_t okAt = xTaskCreatePinnedToCore(
      task_atuacao, "T_ATUACAO", STACK_T_ATUACAO, nullptr, PRIO_T_ATUACAO, nullptr, CORE_CRITICO);
  const BaseType_t okRx = xTaskCreatePinnedToCore(
      task_rx, "T_RX", STACK_T_RX, nullptr, PRIO_T_RX, nullptr, CORE_CRITICO);
  const BaseType_t okTxAck = xTaskCreatePinnedToCore(
      task_tx_ack, "T_TX_ACK", STACK_T_TX_ACK, nullptr, PRIO_T_TX_ACK, nullptr, CORE_REDE_SUP);
  const BaseType_t okSup = xTaskCreatePinnedToCore(
      task_sup, "T_SUP", STACK_T_SUP, nullptr, PRIO_T_SUP, nullptr, CORE_REDE_SUP);

  if (okAt != pdPASS || okRx != pdPASS || okTxAck != pdPASS || okSup != pdPASS) {
    entrar_erro_boot("rtos_tasks");
  }

  Serial.println("[BOOT] T03 OK -> ABERTA (fail-safe). Digite HELP para comandos.");

  // Encerra a loopTask padrão do Arduino para deixar o Core 1 dedicado a T_ATUACAO e T_RX.
  vTaskDelete(nullptr);
}

void loop() {
  // Não utilizado: a loopTask é encerrada ao final de setup().
}
