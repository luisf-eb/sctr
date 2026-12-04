#pragma once

// ============================================================================
// Configuração local de rede e identificação do Módulo 6
//
// Copie este arquivo para `config_local.h` na mesma pasta (`include/`) e ajuste
// os valores da sua rede Wi-Fi e sub-rede IPv4. O arquivo `config_local.h` é
// ignorado pelo Git (.gitignore) para não versionar credenciais.
// ============================================================================

// Credenciais Wi-Fi 2,4 GHz (roteador dedicado da bancada ou roteador de teste)
#define WIFI_SSID "SCTR-BANCADA"
#define WIFI_PASS "senha-da-rede"

// Endereço IPv4 estático reservado para o Módulo 6 (fora da faixa DHCP)
#define STATIC_IP_OCTETS   192, 168, 1, 50
#define GATEWAY_IP_OCTETS  192, 168, 1, 1
#define SUBNET_MASK_OCTETS 255, 255, 255, 0

// 0 = broadcast direcionado da sub-rede (ex.: 192.168.1.255, recomendado no Windows)
// 1 = broadcast limitado global (255.255.255.255)
#define USE_LIMITED_BROADCAST 0

// Vínculo lógico Unidade de Medição (Módulo 1/2) <-> Chave física (Módulo 6/3)
#define ID_MU_LOCAL    "MU-01"
#define ID_CHAVE_LOCAL "CH-01"
