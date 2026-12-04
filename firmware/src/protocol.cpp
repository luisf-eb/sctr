#include "protocol.h"

#include <ArduinoJson.h>
#include <stdio.h>
#include <string.h>

#include "config.h"

namespace {

// Documento JSON estático (sem malloc/free no caminho crítico — requisito TR-06).
StaticJsonDocument<JSON_DOC_CAPACITY> g_docRx;

bool ler_texto_nao_vazio(JsonVariantConst v, const char*& out) {
  if (!v.is<const char*>()) {
    return false;
  }
  const char* s = v.as<const char*>();
  if (s == nullptr || s[0] == '\0') {
    return false;
  }
  out = s;
  return true;
}

bool ler_uint32_estrito(JsonVariantConst v, uint32_t& out) {
  if (v.isNull() || v.is<bool>()) {
    return false;
  }
  if (v.is<uint32_t>()) {
    out = v.as<uint32_t>();
    return true;
  }
  if (v.is<int32_t>()) {
    const int32_t val = v.as<int32_t>();
    if (val < 0) {
      return false;
    }
    out = static_cast<uint32_t>(val);
    return true;
  }
  return false;
}

}  // namespace

ResultadoParse protocol_decodificar_pacote(
    const uint8_t* dados,
    size_t len,
    int64_t tRxUs,
    EventoCmd& outEv) {
  if (dados == nullptr || len == 0 || len > RX_BUF_MAX_BYTES) {
    return ResultadoParse::INVALIDO;
  }

  g_docRx.clear();
  const DeserializationError err =
      deserializeJson(g_docRx, reinterpret_cast<const char*>(dados), len);
  if (err || !g_docRx.is<JsonObject>()) {
    return ResultadoParse::INVALIDO;
  }

  const char* tipo = nullptr;
  if (!ler_texto_nao_vazio(g_docRx["tipo"], tipo)) {
    return ResultadoParse::INVALIDO;
  }

  // Pacote 101/1 — TRIP (aceita "TRIP" e "100/20" por compatibilidade com TR-02)
  if (strcmp(tipo, "TRIP") == 0 || strcmp(tipo, "100/20") == 0) {
    const char* idMu = nullptr;
    const char* estado = nullptr;
    uint32_t idEvento = 0;

    if (!ler_texto_nao_vazio(g_docRx["idMU"], idMu) ||
        !ler_uint32_estrito(g_docRx["idEvento"], idEvento) ||
        !ler_texto_nao_vazio(g_docRx["estado"], estado)) {
      return ResultadoParse::INVALIDO;
    }

    TipoEvento tipoEv;
    if (strcmp(estado, "INICIO") == 0) {
      tipoEv = TipoEvento::TRIP_INICIO;
    } else if (strcmp(estado, "FIM") == 0) {
      tipoEv = TipoEvento::TRIP_FIM;
    } else {
      return ResultadoParse::INVALIDO;
    }

    if (strcmp(idMu, ID_MU_LOCAL) != 0) {
      return ResultadoParse::OUTRO_DISPOSITIVO;
    }

    outEv.tipo = tipoEv;
    outEv.idEvento = idEvento;
    outEv.idRequisicao = 0;
    outEv.tRxUs = tRxUs;
    return ResultadoParse::VALIDO;
  }

  // Pacote 103/2 — CMD_CHAVE (Módulo 3)
  if (strcmp(tipo, "CMD_CHAVE") == 0) {
    const char* idChave = nullptr;
    const char* acao = nullptr;
    uint32_t idRequisicao = 0;

    if (!ler_texto_nao_vazio(g_docRx["idChave"], idChave) ||
        !ler_texto_nao_vazio(g_docRx["acao"], acao) ||
        !ler_uint32_estrito(g_docRx["idRequisicao"], idRequisicao)) {
      return ResultadoParse::INVALIDO;
    }

    TipoEvento tipoEv;
    if (strcmp(acao, "ABRIR") == 0) {
      tipoEv = TipoEvento::CMD_ABRIR;
    } else if (strcmp(acao, "FECHAR") == 0) {
      tipoEv = TipoEvento::CMD_FECHAR;
    } else {
      return ResultadoParse::INVALIDO;
    }

    if (strcmp(idChave, ID_CHAVE_LOCAL) != 0) {
      return ResultadoParse::OUTRO_DISPOSITIVO;
    }

    outEv.tipo = tipoEv;
    outEv.idEvento = 0;
    outEv.idRequisicao = idRequisicao;
    outEv.tRxUs = tRxUs;
    return ResultadoParse::VALIDO;
  }

  return ResultadoParse::INVALIDO;
}

int protocol_formatar_est_chave(
    char* buf,
    size_t bufSize,
    EstadoFisico estadoChave,
    bool bloqueadaTrip,
    uint32_t ultimoIdReq,
    uint32_t timestampMs) {
  if (buf == nullptr || bufSize == 0) {
    return -1;
  }

  const int n = snprintf(
      buf,
      bufSize,
      "{\"tipo\":\"EST_CHAVE\",\"idChave\":\"%s\",\"estado\":\"%s\","
      "\"bloqueadaTrip\":%s,\"idRequisicao\":%lu,\"timestampMs\":%lu}",
      ID_CHAVE_LOCAL,
      nome_estado_fisico(estadoChave),
      bloqueadaTrip ? "true" : "false",
      static_cast<unsigned long>(ultimoIdReq),
      static_cast<unsigned long>(timestampMs));

  if (n <= 0 || static_cast<size_t>(n) >= bufSize) {
    return -1;
  }
  return n;
}
