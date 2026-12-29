# dog-feeder-monitor

Usa uma câmara com RTSP (por exemplo, uma Tapo C110) para confirmar que o alimentador automático do cão deitou a ração. Se cair pouco ou nada, ou se a câmara falhar, envia um e-mail com uma fotografia. Se correr bem, não incomoda.

![Exemplos ilustrados: taça vazia, dose normal, dose a menos e infravermelhos](docs/exemplos.svg)

*Desenhos ilustrativos. O círculo a tracejado é a zona analisada.*

## Como funciona

```mermaid
flowchart TD
    A["Espera pela próxima refeição"] -->|"1 minuto antes"| B["Lê o vídeo da câmara"]
    B --> C{"A câmara respondeu?"}
    C -->|Não| M["Envia e-mail"]
    C -->|Sim| D["Recorta a taça e ignora imagens com movimento"]
    D --> E{"Viu a taça antes e depois?"}
    E -->|Não| M
    E -->|Sim| F["Estima os gramas que caíram"]
    F --> G{"Caiu pelo menos 60% do esperado?"}
    G -->|Não| M
    G -->|Sim| H["Regista no log"]
    M --> A
    H --> A
```

1. Um minuto antes de cada refeição, lê o vídeo da câmara (2 imagens por segundo, durante 3 minutos).
2. Mede a parte da taça com textura de ração. Ignora as imagens em que o cão está a tapar a taça ou a comer.
3. Converte essa medida em gramas, com base na tua calibração, e desconta o que já lá estava.
4. Envia um e-mail se cair menos de 60% do esperado, ou se não conseguir ver a taça.

## Instalação

Precisa de Docker (na Synology, o pacote Container Manager).

1. Na app Tapo, cria uma **Conta da câmara** nas definições avançadas da câmara. Convém também fixar o IP da câmara no router.
2. Na conta Google que envia os e-mails, ativa a verificação em dois passos e cria uma **palavra-passe de app**.
3. Copia a configuração de exemplo e preenche-a:

   ```bash
   cp config.example.toml config.toml && chmod 600 config.toml && mkdir -p data
   ```

4. Constrói a imagem e testa o e-mail:

   ```bash
   docker compose build
   ```

   ```bash
   docker compose run --rm alimentador test-email
   ```

5. Tira uma fotografia e abre `data/snapshot.jpg`. Ajusta `[bowl]` até o círculo ficar no **fundo** da taça, sem apanhar o rebordo:

   ```bash
   docker compose run --rm alimentador snapshot
   ```

6. Calibra (ver abaixo) e põe a correr:

   ```bash
   docker compose up -d
   ```

## Calibração

Pesa a ração, espalha-a como o alimentador a deixa e regista cada quantidade. Começa pela taça vazia:

```bash
docker compose run --rm alimentador calibrate 0
```

Repete com 25, 50, 60 e 100 (esta última serve para quando sobra ração da refeição anterior). Depois faz tudo outra vez às escuras, com a câmara em infravermelhos: o modo é detetado automaticamente. Se mudares a câmara, a taça ou o círculo, apaga `data/calibration.json` e recalibra.

Para saber quantos gramas dá cada dose do alimentador, vê o [exemplo de medição](docs/doses.md).

## Limitações

- Distingue "nada", "cerca de metade" e "normal", mas não 45 g de 50 g.
- Se o cão tapar a taça desde o primeiro instante, o resultado é inconclusivo e recebes um e-mail, mesmo que a ração tenha caído.
- Se a NAS ou a internet falharem, não há aviso nenhum.
- Não substitui alguém que possa ir ver o cão.

## Testes

`tests/simulate.py` gera vídeos simulados (dose normal, falha, cão a comer, infravermelhos, câmara em baixo) e não envia e-mails:

```bash
docker compose build && docker compose run --rm --entrypoint python -v ./tests/simulate.py:/simulate.py:ro alimentador /simulate.py
```

## Privacidade

`config.toml` (passwords) e `data/` (fotografias da casa) estão no `.gitignore`. Nunca os publiques.

## Licença

[GPL-3.0](LICENSE)
