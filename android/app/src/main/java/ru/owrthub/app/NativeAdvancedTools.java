package ru.owrthub.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.net.Uri;
import android.os.Handler;
import android.view.View;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import org.json.JSONArray;
import org.json.JSONObject;

/** Native Android UI for Hardware Health, Firmware Upgrade (+ ImageBuilder), and Management Channels. */
final class NativeAdvancedTools {
  private static Runnable pendingHealthLoad;
  private static Runnable pendingFirmwareLoad;

  private NativeAdvancedTools() {}

  static void onSessionReady(String tool) {
    if ("health".equals(tool) && pendingHealthLoad != null) pendingHealthLoad.run();
    if ("firmware".equals(tool) && pendingFirmwareLoad != null) pendingFirmwareLoad.run();
  }

  static String titleFor(String tool) {
    if ("health".equals(tool)) return "Здоровье и Podkop";
    if ("firmware".equals(tool)) return "Прошивка (sysupgrade)";
    if ("channels".equals(tool)) return "Каналы управления";
    return "Инструмент";
  }

  static void buildHealth(
      Activity act,
      NativeUi ui,
      LinearLayout content,
      HubApiClient api,
      String routerId,
      JSONObject router,
      ExecutorService net,
      Handler handler) {
    TextView healthBadge = ui.text("Здоровье · загрузка…", 14, true);
    healthBadge.setTextColor(ui.MUTED);
    TextView summary = ui.body("Загрузка телеметрии Hardware Health и бэкапов…");
    LinearLayout card = ui.card();
    card.addView(ui.text("Состояние оборудования", 16, true));
    card.addView(ui.spacer(6));
    card.addView(healthBadge);
    card.addView(ui.spacer(8));
    card.addView(summary);
    content.addView(card);
    content.addView(ui.spacer(12));

    LinearLayout bakCard = ui.card();
    bakCard.addView(ui.text("Бэкап конфигурации на VPS", 16, true));
    bakCard.addView(ui.spacer(6));
    TextView bakStatus = ui.body("Проверка бэкапов…");
    bakCard.addView(bakStatus);
    bakCard.addView(ui.spacer(8));
    final Button[] bakBtnRef = {null};
    Button bakBtn = ui.button("Создать бэкап сейчас", NativeUi.Style.SECONDARY, () -> {
      if (bakBtnRef[0] != null) bakBtnRef[0].setEnabled(false);
      bakStatus.setText("Создание бэкапа на роутере…");
      net.execute(() -> {
        boolean ok = false;
        String msg;
        try {
          JSONObject r = api.post("/api/router/" + Uri.encode(routerId) + "/backups/create", new JSONObject());
          ok = r.optBoolean("ok");
          msg = ok ? "✓ OK: бэкап сохранён на VPS" : ("Ошибка: " + r.optString("error", "сбой"));
        } catch (Exception e) {
          msg = "Ошибка: " + e.getMessage();
        }
        boolean finalOk = ok;
        String finalMsg = msg;
        handler.post(() -> {
          if (bakBtnRef[0] != null) bakBtnRef[0].setEnabled(true);
          bakStatus.setText(finalMsg);
          if (finalOk && pendingHealthLoad != null) pendingHealthLoad.run();
        });
      });
    });
    bakBtnRef[0] = bakBtn;
    bakCard.addView(bakBtn);
    content.addView(bakCard);
    content.addView(ui.spacer(12));

    JSONObject st = router.optJSONObject("status");
    JSONObject podkop = st == null ? null : st.optJSONObject("podkop");
    LinearLayout pCard = ui.card();
    boolean pkInstalled = podkop != null && podkop.optBoolean("installed");
    boolean bug = pkInstalled && podkop.optBoolean("direct_bug");
    boolean pkUp = pkInstalled && podkop.optBoolean("singbox_up");
    pCard.addView(ui.text("Интеграция Podkop", 16, true));
    pCard.addView(ui.spacer(6));
    TextView pInfo =
        ui.text(
            !pkInstalled
                ? "Podkop · не установлен (или старый агент)"
                : bug
                    ? "Podkop · DIRECT_BUG (пустое правило direct-out)"
                    : (pkUp ? "Podkop ✓ OK" : "Podkop · Остановлен"),
            14,
            true);
    pInfo.setTextColor(!pkInstalled ? ui.MUTED : bug ? ui.RED : (pkUp ? ui.GREEN : ui.AMBER));
    pCard.addView(pInfo);
    pCard.addView(ui.spacer(10));
    TextView pRes = ui.body("");
    pRes.setVisibility(View.GONE);
    final Button[] healBtnRef = {null};
    Button healBtn =
        ui.button(
            bug ? "Исправить Podkop DIRECT_BUG" : "Проверить / перезапустить Podkop",
            bug ? NativeUi.Style.DANGER : NativeUi.Style.SECONDARY,
            () -> {
              if (healBtnRef[0] != null) healBtnRef[0].setEnabled(false);
              pRes.setVisibility(View.VISIBLE);
              pRes.setText("Выполняется podkop-heal на роутере…");
              net.execute(
                  () -> {
                    String msg;
                    try {
                      JSONObject r =
                          api.post(
                              "/api/router/" + Uri.encode(routerId) + "/podkop-heal",
                              new JSONObject());
                      msg = r.optBoolean("ok")
                          ? "✓ OK: " + r.optString("output", "выполнено")
                          : "Ошибка: " + r.optString("error", "сбой");
                    } catch (Exception e) {
                      msg = "Ошибка: " + e.getMessage();
                    }
                    String finalMsg = msg;
                    handler.post(() -> {
                      if (healBtnRef[0] != null) healBtnRef[0].setEnabled(true);
                      pRes.setText(finalMsg);
                    });
                  });
            });
    healBtnRef[0] = healBtn;
    pCard.addView(healBtn);
    pCard.addView(ui.spacer(6));
    pCard.addView(pRes);
    content.addView(pCard);
    content.addView(ui.spacer(12));

    pendingHealthLoad = () -> {
      if (net.isShutdown()) return;
      net.execute(
        () -> {
          StringBuilder sb = new StringBuilder();
          try {
            JSONObject h = api.get("/api/router/" + Uri.encode(routerId) + "/hardware-health");
            JSONObject b = api.get("/api/router/" + Uri.encode(routerId) + "/backups");
            JSONArray samples = h.optJSONArray("samples");
            JSONArray trans = h.optJSONArray("transitions");
            JSONArray backups = b.optJSONArray("items");
            int sCount = samples == null ? 0 : samples.length();
            String hStatus = "UNKNOWN";
            if (sCount > 0) {
              hStatus = samples.optJSONObject(0).optString("status", "UNKNOWN");
            } else if (st != null && st.optJSONObject("health") != null) {
              hStatus = st.optJSONObject("health").optString("status", "UNKNOWN");
            }
            final String badgeText = "HEALTHY".equals(hStatus)
                ? "Здоровье ✓ OK"
                : ("UNKNOWN".equals(hStatus) ? "Здоровье · нет данных (обновите агент)" : "Здоровье · " + hStatus);
            final int badgeColor = "HEALTHY".equals(hStatus)
                ? ui.GREEN
                : ("WATCH".equals(hStatus) ? ui.AMBER : ("WARNING".equals(hStatus) || "CRITICAL".equals(hStatus) ? ui.RED : ui.MUTED));
            final String bakMsg;
            if (backups != null && backups.length() > 0) {
              JSONObject lb = backups.optJSONObject(0);
              long kb = Math.round(lb.optDouble("size_bytes", 0) / 1024.0);
              bakMsg = "Последний бэкап (" + lb.optString("kind", "backup") + "): "
                  + ("OK".equals(lb.optString("status")) ? "✓ OK" : lb.optString("status"))
                  + " · " + kb + " КБ (всего: " + backups.length() + ")";
            } else {
              bakMsg = "Бэкапов пока нет (создастся автоматически при подключении)";
            }
            handler.post(() -> {
              healthBadge.setText(badgeText);
              healthBadge.setTextColor(badgeColor);
              bakStatus.setText(bakMsg);
            });
            sb.append("Сэмплов в истории: ").append(sCount);
            sb.append(" · Бэкапов на VPS: ").append(backups == null ? 0 : backups.length()).append("\n\n");
            if (sCount > 0) {
              JSONObject last = samples.optJSONObject(0);
              sb.append("Статус: ").append(last.optString("status", "UNKNOWN")).append("\n");
              if (!last.isNull("overlay_used_pct"))
                sb.append("Overlay: ").append(String.format(Locale.US, "%.1f%%", last.optDouble("overlay_used_pct"))).append("\n");
              if (!last.isNull("mem_available_kb"))
                sb.append("RAM доступно: ").append(Math.round(last.optDouble("mem_available_kb") / 1024.0)).append(" МБ\n");
              sb.append("NAND ECC fail: ").append(last.optInt("ecc_failures_max", 0));
              sb.append(" · Bad blocks: ").append(last.optInt("bad_blocks_max", 0));
              sb.append(" · UBIFS err: ").append(last.optInt("ubifs_errors", 0)).append("\n");
              if (!last.optString("reason").isEmpty())
                sb.append("Причина: ").append(last.optString("reason")).append("\n");
              if (!last.optString("recommendation").isEmpty())
                sb.append("Рекомендация: ").append(last.optString("recommendation")).append("\n");
              List<String> boots = new ArrayList<>();
              for (int i = sCount - 1; i >= 0; i--) {
                String bid = samples.optJSONObject(i).optString("boot_id", "");
                if (!bid.isEmpty() && (boots.isEmpty() || !boots.get(boots.size() - 1).equals(bid)))
                  boots.add(bid);
              }
              if (!boots.isEmpty()) {
                sb.append("\nПерезагрузки (boot_id): ");
                int start = Math.max(0, boots.size() - 5);
                for (int i = start; i < boots.size(); i++) {
                  if (i > start) sb.append(" → ");
                  String bid = boots.get(i);
                  sb.append(bid.length() > 8 ? bid.substring(0, 8) : bid);
                }
                sb.append("\n");
              }
            }
            if (trans != null && trans.length() > 0) {
              sb.append("\nПоследние переходы статуса:\n");
              for (int i = 0; i < Math.min(5, trans.length()); i++) {
                JSONObject t = trans.optJSONObject(i);
                sb.append("• ")
                    .append(t.optString("from_status", "—"))
                    .append(" → ")
                    .append(t.optString("to_status", "—"));
                if (!t.optString("reason").isEmpty()) sb.append(" (").append(t.optString("reason")).append(")");
                sb.append("\n");
              }
            }
          } catch (Exception e) {
            sb.append("Ошибка загрузки телеметрии: ").append(e.getMessage());
          }
          String text = sb.toString().trim();
          handler.post(() -> summary.setText(text));
        });
    };
  }

  static void buildFirmware(
      Activity act,
      NativeUi ui,
      LinearLayout content,
      HubApiClient api,
      String routerId,
      JSONObject router,
      ExecutorService net,
      Handler handler) {
    JSONObject st = router.optJSONObject("status");
    String board = st == null ? "unknown" : st.optString("board", st.optString("model", "unknown"));
    String rel = st == null ? "unknown" : st.optString("release", "unknown");

    LinearLayout infoCard = ui.card();
    infoCard.addView(ui.text("Устройство: " + board, 14, true));
    infoCard.addView(ui.spacer(4));
    infoCard.addView(ui.body("Текущая ОС: " + rel));
    content.addView(infoCard);
    content.addView(ui.spacer(12));

    // Step 1
    LinearLayout step1Card = ui.card();
    TextView s1Status = ui.text("", 13, true);
    s1Status.setVisibility(View.GONE);
    TextView s1Err = ui.body("");
    s1Err.setVisibility(View.GONE);
    Button s1Btn =
        ui.button(
            "1. Preflight и бэкап на VPS",
            NativeUi.Style.PRIMARY,
            () -> {
              s1Status.setVisibility(View.VISIBLE);
              s1Status.setTextColor(ui.BLUE);
              s1Status.setText("Выполняется…");
              s1Err.setVisibility(View.GONE);
              net.execute(
                  () -> {
                    try {
                      JSONObject res =
                          api.post(
                              "/api/router/" + Uri.encode(routerId) + "/firmware/preflight",
                              new JSONObject().put("create_backup", true));
                      boolean ok = res.optBoolean("ok");
                      handler.post(
                          () -> {
                            if (ok) {
                              s1Status.setTextColor(ui.GREEN);
                              s1Status.setText("✓ OK");
                            } else {
                              s1Status.setTextColor(ui.RED);
                              s1Status.setText("Ошибка");
                              s1Err.setVisibility(View.VISIBLE);
                              s1Err.setText(res.optString("error", res.toString()));
                            }
                          });
                    } catch (Exception e) {
                      handler.post(
                          () -> {
                            s1Status.setTextColor(ui.RED);
                            s1Status.setText("Ошибка: " + e.getMessage());
                          });
                    }
                  });
            });
    step1Card.addView(s1Btn);
    step1Card.addView(ui.spacer(6));
    step1Card.addView(s1Status);
    step1Card.addView(s1Err);
    content.addView(step1Card);
    content.addView(ui.spacer(12));

    // Step 2
    LinearLayout step2Card = ui.card();
    step2Card.addView(ui.text("2. Выбор и проверка образа (.bin)", 15, true));
    step2Card.addView(ui.spacer(8));
    EditText urlField = ui.field("URL образа OpenWrt", "", false);
    EditText shaField = ui.field("Ожидаемый SHA-256", "", false);
    EditText verField = ui.field("Целевая версия", "", false);
    TextView suggestHint = ui.body("Подбор официального образа по модели…");
    TextView s2Status = ui.text("", 13, true);
    s2Status.setVisibility(View.GONE);
    step2Card.addView(urlField);
    step2Card.addView(ui.spacer(8));
    step2Card.addView(shaField);
    step2Card.addView(ui.spacer(8));
    step2Card.addView(verField);
    step2Card.addView(ui.spacer(8));
    step2Card.addView(suggestHint);
    step2Card.addView(ui.spacer(10));

    final int[] stagedJobId = {0};
    final Button[] s3BtnRef = {null};
    Button s2Btn =
        ui.button(
            "2. Залить и проверить (sysupgrade -T)",
            NativeUi.Style.PRIMARY,
            () -> {
              String u = urlField.getText().toString().trim();
              if (u.isEmpty()) {
                s2Status.setVisibility(View.VISIBLE);
                s2Status.setTextColor(ui.RED);
                s2Status.setText("Укажите URL образа");
                return;
              }
              s2Status.setVisibility(View.VISIBLE);
              s2Status.setTextColor(ui.BLUE);
              s2Status.setText("Загрузка на роутер и sysupgrade -T…");
              net.execute(
                  () -> {
                    try {
                      JSONObject body =
                          new JSONObject()
                              .put("image_url", u)
                              .put("expected_sha256", shaField.getText().toString().trim())
                              .put("target_version", verField.getText().toString().trim());
                      JSONObject res =
                          api.post(
                              "/api/router/" + Uri.encode(routerId) + "/firmware/stage", body);
                      boolean ok = res.optBoolean("ok");
                      handler.post(
                          () -> {
                            if (ok) {
                              stagedJobId[0] = res.optInt("job_id", 0);
                              s2Status.setTextColor(ui.GREEN);
                              s2Status.setText("✓ OK");
                              if (s3BtnRef[0] != null) s3BtnRef[0].setEnabled(true);
                            } else {
                              s2Status.setTextColor(ui.RED);
                              s2Status.setText("Ошибка: " + res.optString("error", "сбой"));
                            }
                          });
                    } catch (Exception e) {
                      handler.post(
                          () -> {
                            s2Status.setTextColor(ui.RED);
                            s2Status.setText("Ошибка: " + e.getMessage());
                          });
                    }
                  });
            });
    step2Card.addView(s2Btn);
    step2Card.addView(ui.spacer(6));
    step2Card.addView(s2Status);
    content.addView(step2Card);
    content.addView(ui.spacer(12));

    // Auto-suggest image URL
    pendingFirmwareLoad = () -> {
      if (net.isShutdown() || !urlField.getText().toString().trim().isEmpty()) return;
      net.execute(
        () -> {
          try {
            JSONObject sg = api.get("/api/router/" + Uri.encode(routerId) + "/firmware/suggest");
            handler.post(
                () -> {
                  if (sg.optBoolean("ok") && !sg.optString("image_url").isEmpty()) {
                    urlField.setText(sg.optString("image_url"));
                    shaField.setText(sg.optString("expected_sha256", ""));
                    verField.setText(sg.optString("target_version", ""));
                    suggestHint.setText(
                        "Подобрано: "
                            + sg.optString("target", "")
                            + " · "
                            + sg.optString("target_version", ""));
                  } else {
                    suggestHint.setText(
                        "Автоподбор не сработал: " + sg.optString("error", "укажите URL вручную"));
                  }
                });
          } catch (Exception e) {
            handler.post(() -> suggestHint.setText("Не удалось подобрать URL: " + e.getMessage()));
          }
        });
    };

    // Step 3
    LinearLayout step3Card = ui.card();
    CheckBox keepBox = new CheckBox(act);
    keepBox.setText("Сохранить настройки при прошивке");
    keepBox.setChecked(true);
    keepBox.setTextColor(ui.TEXT);
    TextView s3Status = ui.text("", 13, true);
    s3Status.setVisibility(View.GONE);
    TextView timerText = ui.body("");
    timerText.setVisibility(View.GONE);
    final boolean[] polling = {false};
    final long[] startMs = {0};

    Button abortBtn =
        ui.button(
            "Прервать",
            NativeUi.Style.DANGER,
            () ->
                new AlertDialog.Builder(act)
                    .setTitle("Прервать прошивку?")
                    .setMessage(
                        "ВНИМАНИЕ! Если sysupgrade уже начал запись во flash-память роутера, прерывание может привести к повреждению прошивки (brick). Попытаться остановить процесс и прекратить ожидание?")
                    .setNegativeButton("Отмена", null)
                    .setPositiveButton(
                        "Прервать",
                        (d, w) -> {
                          polling[0] = false;
                          net.execute(
                              () -> {
                                String note = "Ожидание прервано.";
                                try {
                                  JSONObject r =
                                      api.post(
                                          "/api/router/" + Uri.encode(routerId) + "/firmware/abort",
                                          new JSONObject().put("job_id", stagedJobId[0]));
                                  note = r.optString("note", note);
                                } catch (Exception ignored) {
                                }
                                String finalNote = note;
                                handler.post(
                                    () -> {
                                      s3Status.setTextColor(ui.AMBER);
                                      s3Status.setText("Прервано");
                                      timerText.setText(finalNote);
                                    });
                              });
                        })
                    .show());
    abortBtn.setVisibility(View.GONE);

    Runnable pollLoop =
        new Runnable() {
          @Override
          public void run() {
            if (!polling[0] || act.isFinishing() || act.isDestroyed()) return;
            long sec = Math.max(0, (System.currentTimeMillis() - startMs[0]) / 1000);
            timerText.setText(
                String.format(
                    Locale.US,
                    "[%02d:%02d] Ожидаем возвращения роутера по heartbeat…",
                    sec / 60,
                    sec % 60));
            net.execute(
                () -> {
                  try {
                    JSONObject jobs = api.get("/api/upgrade/jobs");
                    JSONArray items = jobs.optJSONArray("items");
                    for (int i = 0; items != null && i < items.length(); i++) {
                      JSONObject j = items.optJSONObject(i);
                      if (j.optInt("id") == stagedJobId[0]) {
                        String state = j.optString("state");
                        if ("VERIFIED".equals(state)) {
                          polling[0] = false;
                          handler.post(
                              () -> {
                                s3Status.setTextColor(ui.GREEN);
                                s3Status.setText("✓ OK");
                                timerText.setText(
                                    "Прошивка подтверждена! Новый boot_id: "
                                        + j.optString("post_boot_id", "OK"));
                                abortBtn.setVisibility(View.GONE);
                              });
                          return;
                        } else if ("FAILED".equals(state)
                            || "OFFLINE_TIMEOUT".equals(state)
                            || "CANCELLED".equals(state)) {
                          polling[0] = false;
                          handler.post(
                              () -> {
                                s3Status.setTextColor(ui.RED);
                                s3Status.setText("Статус: " + state);
                                timerText.setText(j.optString("error", state));
                                abortBtn.setVisibility(View.GONE);
                              });
                          return;
                        }
                      }
                    }
                  } catch (Exception ignored) {
                  }
                  if (polling[0]) handler.postDelayed(this, 3000);
                });
          }
        };

    Button s3Btn =
        ui.button(
            "3. Прошить роутер (sysupgrade)",
            NativeUi.Style.DANGER,
            () ->
                new AlertDialog.Builder(act)
                    .setTitle("Запуск sysupgrade")
                    .setMessage("Запустить прошивку на " + routerId + "? Роутер перезагрузится.")
                    .setNegativeButton("Отмена", null)
                    .setPositiveButton(
                        "Прошить",
                        (d, w) -> {
                          s3Status.setVisibility(View.VISIBLE);
                          s3Status.setTextColor(ui.BLUE);
                          s3Status.setText("Отправка команды…");
                          timerText.setVisibility(View.VISIBLE);
                          net.execute(
                              () -> {
                                try {
                                  JSONObject res =
                                      api.post(
                                          "/api/router/" + Uri.encode(routerId) + "/firmware/flash",
                                          new JSONObject()
                                              .put("job_id", stagedJobId[0])
                                              .put("keep_settings", keepBox.isChecked())
                                              .put("confirm", true));
                                  boolean ok = res.optBoolean("ok");
                                  handler.post(
                                      () -> {
                                        if (ok) {
                                          polling[0] = true;
                                          startMs[0] = System.currentTimeMillis();
                                          s3Status.setText("Прошивка запущена");
                                          abortBtn.setVisibility(View.VISIBLE);
                                          handler.post(pollLoop);
                                        } else {
                                          s3Status.setTextColor(ui.RED);
                                          s3Status.setText("Ошибка: " + res.optString("error", "сбой"));
                                        }
                                      });
                                } catch (Exception e) {
                                  handler.post(
                                      () -> {
                                        s3Status.setTextColor(ui.RED);
                                        s3Status.setText("Ошибка: " + e.getMessage());
                                      });
                                }
                              });
                        })
                    .show());
    s3Btn.setEnabled(false);
    s3BtnRef[0] = s3Btn;
    step3Card.addView(keepBox);
    step3Card.addView(ui.spacer(8));
    step3Card.addView(s3Btn);
    step3Card.addView(ui.spacer(6));
    step3Card.addView(s3Status);
    step3Card.addView(timerText);
    step3Card.addView(ui.spacer(6));
    step3Card.addView(abortBtn);
    content.addView(step3Card);
    content.addView(ui.spacer(12));

    // ImageBuilder optional generator
    LinearLayout ibCard = ui.card();
    ibCard.addView(ui.text("Кастомный SquashFS (ImageBuilder)", 15, true));
    ibCard.addView(ui.spacer(6));
    CheckBox ibTs = new CheckBox(act);
    ibTs.setText("Включить Tailscale");
    ibTs.setTextColor(ui.TEXT);
    CheckBox ibPk = new CheckBox(act);
    ibPk.setText("Включить Podkop");
    ibPk.setTextColor(ui.TEXT);
    EditText ibInc = ui.field("Добавить пакеты (через пробел)", "", false);
    EditText ibExc = ui.field("Исключить пакеты (через пробел)", "", false);
    TextView ibOut = ui.body("");
    ibOut.setTypeface(ui.mono);
    ibOut.setTextIsSelectable(true);
    ibOut.setVisibility(View.GONE);
    Button ibBtn =
        ui.button(
            "Сгенерировать команду make image",
            NativeUi.Style.SECONDARY,
            () ->
                net.execute(
                    () -> {
                      try {
                        JSONObject res =
                            api.post(
                                "/api/router/" + Uri.encode(routerId) + "/firmware/imagebuilder",
                                new JSONObject()
                                    .put("target_version", verField.getText().toString().trim())
                                    .put("include_tailscale", ibTs.isChecked())
                                    .put("include_podkop", ibPk.isChecked())
                                    .put("include_packages", ibInc.getText().toString().trim())
                                    .put("exclude_packages", ibExc.getText().toString().trim()));
                        handler.post(
                            () -> {
                              ibOut.setVisibility(View.VISIBLE);
                              ibOut.setText(
                                  res.optBoolean("ok")
                                      ? res.optString("command")
                                          + "\n\nImageBuilder: "
                                          + res.optString("imagebuilder_url")
                                      : "Ошибка: " + res.optString("error", "сбой"));
                            });
                      } catch (Exception e) {
                        handler.post(
                            () -> {
                              ibOut.setVisibility(View.VISIBLE);
                              ibOut.setText("Ошибка: " + e.getMessage());
                            });
                      }
                    }));
    ibCard.addView(ibTs);
    ibCard.addView(ibPk);
    ibCard.addView(ibInc);
    ibCard.addView(ui.spacer(6));
    ibCard.addView(ibExc);
    ibCard.addView(ui.spacer(8));
    ibCard.addView(ibBtn);
    ibCard.addView(ui.spacer(8));
    ibCard.addView(ibOut);
    content.addView(ibCard);
  }

  static void buildChannels(
      Activity act,
      NativeUi ui,
      LinearLayout content,
      HubApiClient api,
      String routerId,
      ExecutorService net,
      Handler handler) {
    LinearLayout card = ui.card();
    card.addView(ui.text("Дополнительный Reverse SSH канал", 15, true));
    card.addView(ui.spacer(8));
    EditText secField = ui.field("Секция UCI", "backup1", false);
    EditText hostField = ui.field("Хост сервера", "", false);
    EditText portField = ui.field("SSH-порт сервера", "22", false);
    EditText userField = ui.field("Пользователь SSH", "root", false);
    EditText rportField = ui.field("Удалённый порт (-R)", "22022", false);
    EditText lportField = ui.field("Локальный порт роутера", "22", false);
    EditText keyField = ui.field("Ключ на роутере", "/etc/dropbear/base-reverse-ed25519", false);
    CheckBox strictBox = new CheckBox(act);
    strictBox.setText("Строгая проверка SSH host key");
    strictBox.setChecked(true);
    strictBox.setTextColor(ui.TEXT);
    TextView chOut = ui.body("");
    chOut.setTypeface(ui.mono);
    chOut.setTextIsSelectable(true);
    chOut.setVisibility(View.GONE);
    final Button[] applyBtnRef = {null};
    Button applyBtn =
        ui.button(
            "Применить на роутер по SSH",
            NativeUi.Style.PRIMARY,
            () -> {
              String host = hostField.getText().toString().trim();
              if (host.isEmpty()) {
                chOut.setVisibility(View.VISIBLE);
                chOut.setText("Укажите хост сервера");
                return;
              }
              final int portVal;
              final int rportVal;
              final int lportVal;
              try {
                String pStr = portField.getText().toString().trim();
                String rpStr = rportField.getText().toString().trim();
                String lpStr = lportField.getText().toString().trim();
                portVal = pStr.isEmpty() ? 22 : Integer.parseInt(pStr);
                rportVal = Integer.parseInt(rpStr);
                lportVal = lpStr.isEmpty() ? 22 : Integer.parseInt(lpStr);
              } catch (NumberFormatException nfe) {
                chOut.setVisibility(View.VISIBLE);
                chOut.setText("Ошибка: укажите корректные числовые порты");
                return;
              }
              if (applyBtnRef[0] != null) applyBtnRef[0].setEnabled(false);
              chOut.setVisibility(View.VISIBLE);
              chOut.setText("Применение конфигурации по SSH…");
              net.execute(
                  () -> {
                    try {
                      JSONObject body =
                          new JSONObject()
                              .put("section", secField.getText().toString().trim())
                              .put("host", host)
                              .put("port", portVal)
                              .put("user", userField.getText().toString().trim())
                              .put("remote_port", rportVal)
                              .put("local_port", lportVal)
                              .put("key_file", keyField.getText().toString().trim())
                              .put("strict_host_key", strictBox.isChecked());
                      JSONObject res =
                          api.post(
                              "/api/router/" + Uri.encode(routerId) + "/channels/apply", body);
                      handler.post(
                          () -> {
                            if (applyBtnRef[0] != null) applyBtnRef[0].setEnabled(true);
                            chOut.setText(
                                res.optBoolean("ok")
                                    ? "✓ OK: " + res.optString("output", "применено")
                                    : "Ошибка: " + res.optString("error", "сбой"));
                          });
                    } catch (Exception e) {
                      handler.post(() -> {
                        if (applyBtnRef[0] != null) applyBtnRef[0].setEnabled(true);
                        chOut.setText("Ошибка: " + e.getMessage());
                      });
                    }
                  });
            });
    applyBtnRef[0] = applyBtn;
    card.addView(secField);
    card.addView(ui.spacer(6));
    card.addView(hostField);
    card.addView(ui.spacer(6));
    card.addView(portField);
    card.addView(ui.spacer(6));
    card.addView(userField);
    card.addView(ui.spacer(6));
    card.addView(rportField);
    card.addView(ui.spacer(6));
    card.addView(lportField);
    card.addView(ui.spacer(6));
    card.addView(keyField);
    card.addView(ui.spacer(6));
    card.addView(strictBox);
    card.addView(ui.spacer(10));
    card.addView(applyBtn);
    card.addView(ui.spacer(8));
    card.addView(chOut);
    content.addView(card);
  }
}
