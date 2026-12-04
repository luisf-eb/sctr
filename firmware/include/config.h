#pragma once

#include <stdint.h>

#if __has_include("config_local.h")
#include "config_local.h"
#define USANDO_CONFIG_EXEMPLO 0
#else
#include "config_local.example.h"
#define USANDO_CONFIG_EXEMPLO 1
#endif

// ============================================================================
// Portas UDP (TR-06 Seção 3.2)
// ============================================================================
constexpr uint16_t UDP_PORT_RX = 5006;  // Recepção: TRIP (101/1) e CMD_CHAVE (103/2)
constexpr uint16_t UDP_PORT_TX = 5002;  // Envio broadcast: EST_CHAVE (103/1)

// ============================================================================
// Mapa de pinos — ESP-WROOM-32 DevKit V1 (TR-06 Tabela 4)
// ============================================================================
constexpr uint8_t PIN_RELE        = 25;  // Driver NPN -> Relé 5 V (HIGH=FECHADA, LOW=ABERTA)
constexpr uint8_t PIN_TESTE       = 26;  // Instrumentação de latência interna (osciloscópio)
constexpr uint8_t PIN_LED_FECHADA = 27;  // LED verde: aceso em FECHADA
constexpr uint8_t PIN_LED_TRIP    = 14;  // LED vermelho: fixo em BLOQUEADA_TRIP, piscando em ERRO
constexpr uint8_t PIN_LED_WIFI    = 33;  // LED azul: fixo conectado, piscando em reconexão
constexpr uint8_t PIN_BTN_RESET   = 32;  // Botão Reset local (INPUT_PULLUP, ativo em LOW)

// ============================================================================
// Arquitetura FreeRTOS dual-core — Deadline Monotonic (TR-06 Tabela 13)
// ============================================================================
constexpr uint8_t CORE_REDE_SUP = 0;  // Pilha Wi-Fi/lwIP + T_SUP (Soft RT)
constexpr uint8_t CORE_CRITICO  = 1;  // T_RX + T_ATUACAO (Hard RT)

constexpr uint8_t PRIO_T_ATUACAO = 20;  // Maior prioridade DM (D = 1,0 ms)
constexpr uint8_t PRIO_T_RX      = 18;  // Segunda prioridade DM (D = 1,5 ms)
constexpr uint8_t PRIO_T_TX_ACK  = 15;  // Despacho de ACK 103/1 no Core 0 (D = 10 ms)
constexpr uint8_t PRIO_T_SUP     = 5;   // Supervisão periódica (D = 50 ms)

constexpr uint32_t STACK_T_ATUACAO = 4096;
constexpr uint32_t STACK_T_RX      = 4096;
constexpr uint32_t STACK_T_TX_ACK  = 3072;
constexpr uint32_t STACK_T_SUP     = 4096;

constexpr uint8_t QUEUE_CMD_DEPTH = 16;
constexpr uint8_t QUEUE_ACK_DEPTH = 8;

// ============================================================================
// Temporização e buffers estáticos (zero alocação dinâmica no caminho crítico)
// ============================================================================
constexpr uint32_t SUP_CYCLE_MS                 = 100;   // Ciclo base da T_SUP
constexpr uint8_t  HEARTBEAT_EVERY_N_CYCLES     = 10;    // 10 * 100 ms = 1.000 ms
constexpr uint8_t  WIFI_RECONNECT_EVERY_N_CYCLES = 30;   // Tentativa não bloqueante a cada 3 s
constexpr uint32_t WIFI_BOOT_WAIT_MS            = 4000;  // Espera inicial opcional no boot
constexpr uint8_t  LED_ERRO_TOGGLE_CYCLES       = 2;     // Pisca 200 ms em ERRO
constexpr uint8_t  LED_WIFI_TOGGLE_CYCLES       = 5;     // Pisca 500 ms sem Wi-Fi
constexpr uint8_t  BTN_DEBOUNCE_SAMPLES         = 2;     // 2 amostras LOW (100 ms) rejeita < 50 ms

constexpr size_t   RX_BUF_MAX_BYTES   = 512;   // Limite de payload aceito (TR-06 / T-06)
constexpr size_t   TX_BUF_MAX_BYTES   = 256;   // Buffer estático para serializar EST_CHAVE
constexpr size_t   JSON_DOC_CAPACITY  = 1024;  // Capacidade do StaticJsonDocument (ArduinoJson v6)
constexpr uint32_t RX_SOCKET_TIMEOUT_MS = 500; // Timeout de recvfrom para checar estado ERRO

constexpr uint32_t SERIAL_BAUD = 115200;
