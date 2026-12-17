#include "cli.h"
#include "network.h"
#include "server.h"
#include <QCryptographicHash>
#include <QDir>
#include <QJsonArray>
#include <QJsonDocument>
#include <QProcess>
#include <QTemporaryDir>
#include <QTest>
#ifdef KOMUNEJO_GUI
#include "window.h"
#include <QCheckBox>
#include <QLabel>
#include <QPlainTextEdit>
#include <QProgressBar>
#include <QPushButton>
#include <QSpinBox>
#include <QTableWidget>
#include <QToolButton>
#endif

using namespace komunejo;

static const QByteArray data = "first chunk" + QByteArray("🦦").repeated(100);
static const QString contact = "https://example.com/user";

static QJsonObject page(QString name = "Photo.jpg", QString mime = "image/jpeg",
                        QByteArray content = data) {
    QJsonObject info{{"url", "https://upload.wikimedia.org/test/" + name},
                     {"descriptionurl", "https://commons.wikimedia.org/wiki/File:" + name},
                     {"size", content.size()},
                     {"width", 3840},
                     {"height", 2160},
                     {"sha1", QString::fromLatin1(
                                  QCryptographicHash::hash(content, QCryptographicHash::Sha1).toHex())},
                     {"mime", mime},
                     {"extmetadata", QJsonObject{{"LicenseShortName", QJsonObject{{"value", "CC0"}}}}}};
    return {{"ns", 6}, {"title", "File:" + name}, {"imageinfo", QJsonArray{info}}};
}

static Response pages(const QJsonArray &entries = {page()}, const QJsonObject &more = {}) {
    QJsonObject result{{"query", QJsonObject{{"pages", entries}}}};
    if (!more.isEmpty())
        result.insert("continue", more);
    return {QJsonDocument(result).toJson()};
}

static Response normal(const Request &req) {
    return req.api() ? pages() : Response{data};
}

static QByteArray read(const QString &path) {
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly))
        return {};
    return file.readAll();
}

class Tests : public QObject {
    Q_OBJECT
    std::unique_ptr<QTemporaryDir> temp;
    Options opt;
    QList<QJsonObject> events;
    std::atomic_bool stop{false};
    QString executable;

    QJsonObject runJob(Server &server, const QList<Source> &sources = {source("File:Photo.jpg")}) {
        events.clear();
        return run(
            sources, opt, [&](const auto &event) { events.append(event); }, stop, server.factory());
    }

private slots:
    void init() {
        temp = std::make_unique<QTemporaryDir>();
        QVERIFY(temp->isValid());
        qputenv("XDG_CONFIG_HOME", temp->filePath("config").toLocal8Bit());
        qputenv("XDG_STATE_HOME", temp->filePath("state").toLocal8Bit());
        qunsetenv("KOMUNEJO_CONTACT");
        qunsetenv("WIKIFETCH_CONTACT");
        executable = QString::fromUtf8(KOMUNEJO_BINARY);
        opt = Options{};
        opt.out = temp->filePath("images");
        opt.contact = contact;
        opt.retries = 0;
        stop = false;
    }

    void input() {
        auto src = source("https://commons.wikimedia.org/wiki/Category%3ASea_otters#section");
        QCOMPARE(src.title, source("sea otters", Commons, Kind::Category).title);
        QCOMPARE(src.kind, Kind::Category);
        auto mobile = source("https://en.m.wikipedia.org/w/index.php?title=Sea+otter%2B");
        QCOMPARE(mobile.host, "en.wikipedia.org");
        QCOMPARE(mobile.title, "Sea otter+");
        QCOMPARE(source("Image:example.jpg").title, "File:Example.jpg");
        QVERIFY_EXCEPTION_THROWN(source("https://example.org/wiki/File:Otter.png"), Error);
        QVERIFY_EXCEPTION_THROWN(source("https://upload.wikimedia.org/wiki/File:a"), Error);
        auto path = temp->filePath("files.txt");
        atomicWrite(
            path,
            "\xef\xbb\xbf# ignored\nexample.jpg\nFile:Sample.png\nhttps://en.wikipedia.org/wiki/Cats\n");
        auto list = readList(path);
        QCOMPARE(list.size(), 3);
        QCOMPARE(list.at(0).kind, Kind::File);
        QCOMPARE(list.at(1).kind, Kind::File);
        QCOMPARE(list.at(2).kind, Kind::Page);
        QVERIFY(!safeName("../../bad").contains('/'));
        QVERIFY(safeName(QString("海").repeated(200) + ".png").toUtf8().size() <= 230);
#ifdef Q_OS_WIN
        QCOMPARE(safeName("C:Photo*?\"|<>.jpg"), "C_Photo______.jpg");
        QCOMPARE(safeName("NUL .txt"), "_NUL .txt");
        QCOMPARE(safeName("COM¹.jpg"), "_COM¹.jpg");
        QCOMPARE(safeName("Photo.jpg. "), "Photo.jpg");
        QCOMPARE(filenameKey("Photo.jpg"), filenameKey("photo.jpg"));
#elif defined(Q_OS_MACOS)
        QCOMPARE(filenameKey("CAFÉ.jpg"), filenameKey("Cafe\u0301.jpg"));
#endif
    }

    void validation() {
        for (auto bad : {"", "x@x.org\nwho", "x@x.org\n", "user", "ü@x.org", "x@x.org (extra)"})
            QVERIFY_EXCEPTION_THROWN(saveContact(bad), Error);
        opt.jobs = 3;
        QVERIFY_EXCEPTION_THROWN(opt.validate(), Error);
        opt.jobs = 2;
        opt.mbps = 26;
        QVERIFY_EXCEPTION_THROWN(opt.validate(), Error);
        opt.mbps = 24;
        opt.extensions = "jpg;png";
        QVERIFY_EXCEPTION_THROWN(opt.validate(), Error);
        atomicWrite(temp->filePath("config/wikifetch/contact"), "old@example.org");
        QCOMPARE(defaultContact(), "old@example.org");
        saveContact(contact);
        QCOMPARE(defaultContact(), contact);
        qputenv("WIKIFETCH_CONTACT", "legacy@example.org");
        QCOMPARE(defaultContact(), "legacy@example.org");
        qputenv("KOMUNEJO_CONTACT", "new@example.org");
        QCOMPARE(defaultContact(), "new@example.org");
    }

    void cycle_data() {
        QTest::addColumn<int>("depth");
        QTest::addColumn<QString>("order");
        QTest::newRow("direct") << 0 << QString("A");
        QTest::newRow("one") << 1 << QString("AB");
        QTest::newRow("all") << -1 << QString("ABC");
    }

    void cycle() {
        QFETCH(int, depth);
        QFETCH(QString, order);
        opt.dryRun = true;
        opt.depth = depth;
        Server server([](const Request &req) {
            auto cat = req.param("gcmtitle").right(1);
            QJsonArray entries{page(), page(cat + ".jpg"), page("x.ogg", "audio/ogg")};
            if (req.param("gcmtype") != "file") {
                QString next = cat == "A" ? "B" : cat == "B" ? "C" : "A";
                entries.append(QJsonObject{{"ns", 14}, {"title", "Category:" + next}});
            }
            return pages(entries);
        });
        auto stats = runJob(server, {source("Category:A")});
        QString actual;
        for (const auto &req : server.requests())
            actual += req.param("gcmtitle").right(1);
        QCOMPARE(actual, order);
        QCOMPARE(stats["found"].toInt(), order.size() + 1);
        QVERIFY(!QFileInfo::exists(opt.out));
    }

    void continuation() {
        opt.dryRun = true;
        opt.extensions = ".JPG";
        Server server([](const Request &req) {
            if (req.param("gimcontinue").isEmpty())
                return pages({page("A.png")}, {{"gimcontinue", "B"}, {"continue", "gimcontinue||"}});
            return pages({page(), page("B.jpg")}, {{"iistart", "old"}});
        });
        QCOMPARE(runJob(server, {source("A+B & C")})["found"].toInt(), 2);
        QCOMPARE(server.requests().size(), 2);
        QCOMPARE(server.requests()[0].param("titles"), "A+B & C");
        QCOMPARE(server.requests()[1].param("continue"), "gimcontinue||");
        opt.limit = 1;
        QCOMPARE(runJob(server, {source("Page")})["found"].toInt(), 1);
        opt.minHeight = 5000;
        QCOMPARE(runJob(server)["found"].toInt(), 0);
        opt.minHeight = 0;
        opt.maxMb = 0.0001;
        QCOMPARE(runJob(server)["found"].toInt(), 0);
    }

    void batching() {
        opt.dryRun = true;
        Server server([](const Request &req) {
            QJsonArray files;
            for (auto title : req.param("titles").split('|'))
                files.append(page(title.mid(5)));
            return pages(files);
        });
        QList<Source> files;
        for (int i = 0; i < 101; ++i)
            files.append(source(QString("File:%1.jpg").arg(i)));
        files.append(files.first());
        QCOMPARE(runJob(server, files)["found"].toInt(), 101);
        auto log = server.requests();
        QCOMPARE(log.size(), 3);
        QCOMPARE(log[0].param("titles").split('|').size(), 50);
        QCOMPARE(log[1].param("titles").split('|').size(), 50);
        QCOMPARE(log[2].param("titles"), "File:100.jpg");
        QVERIFY(log[0].param("iiprop").contains("sha1"));
    }

    void resume_data() {
        QTest::addColumn<bool>("ranges");
        QTest::addColumn<QString>("cache");
        QTest::newRow("range") << true << QString(".komunejo");
        QTest::newRow("restart") << false << QString(".komunejo");
        QTest::newRow("legacy") << true << QString(".wikifetch");
    }

    void resume() {
        QFETCH(bool, ranges);
        QFETCH(QString, cache);
        Server interrupted([](const Request &req) {
            return req.api() ? pages() : Response{data.left(10), 200, "Content-Length: 411\r\n"};
        });
        QCOMPARE(runJob(interrupted)["failed"].toInt(), 1);
        auto target = opt.out + "/Photo.jpg";
        QVERIFY(!QFileInfo::exists(target));
        if (cache == ".wikifetch")
            QVERIFY(QDir(opt.out).rename(".komunejo", cache));
        QDir folder(opt.out + "/" + cache);
        auto parts = folder.entryList({"*.part"});
        QCOMPARE(parts.size(), 1);
        QVERIFY(parts.first().startsWith("4cd34cb8f2c8f86aace5-"));
        QCOMPARE(read(folder.filePath(parts.first())), data.left(10));
        Server resumed([ranges](const Request &req) {
            if (req.api() || !ranges)
                return normal(req);
            return Response{data.mid(10), 206, "Content-Range: bytes 10-410/411\r\n"};
        });
        QCOMPARE(runJob(resumed)["downloaded"].toInt(), 1);
        QVERIFY(resumed.requests().last().headers.toLower().contains("range: bytes=10-"));
        QCOMPARE(read(target), data);
        opt.metadata = true;
        QCOMPARE(runJob(resumed)["verified"].toInt(), 1);
        auto json = QJsonDocument::fromJson(read(folder.filePath("metadata/Photo.jpg.json"))).object();
        QCOMPARE(json["credits"].toObject()["LicenseShortName"].toString(), "CC0");
        QVERIFY(resumed.requests().last().param("iiprop").contains("extmetadata"));
    }

    void invalidMetadataAndCollision() {
        opt.dryRun = true;
        Server server([](const Request &) {
            auto bad = page("Bad.jpg");
            auto info = bad["imageinfo"].toArray().first().toObject();
            info["url"] = "https://upload.wikimedia.org.example.org/bad.jpg";
            bad["imageinfo"] = QJsonArray{info};
            return pages({bad, page("A/B.jpg"), page("A_B.jpg", "image/jpeg", "other"),
                          QJsonObject{{"ns", 6}, {"title", "File:Missing.jpg"}}});
        });
        auto stats = runJob(server);
        QCOMPARE(stats["failed"].toInt(), 3);
        QCOMPARE(stats["found"].toInt(), 1);
        QCOMPARE(server.requests().size(), 1);
    }

    void conflict() {
        auto dest = opt.out + "/Photo.jpg";
        auto existing = QByteArray(data.size(), 'x');
        atomicWrite(dest, existing);
        Server bad([](const Request &req) {
            return req.api() ? pages() : Response{QByteArray(data.size(), '?')};
        });
        QCOMPARE(runJob(bad)["failed"].toInt(), 1);
        QCOMPARE(bad.requests().size(), 1);
        opt.overwrite = true;
        QCOMPARE(runJob(bad)["failed"].toInt(), 1);
        QCOMPARE(read(dest), existing);
        Server good(normal);
        QCOMPARE(runJob(good)["downloaded"].toInt(), 1);
        QCOMPARE(read(dest), data);
    }

    void destinationRace() {
        auto dest = opt.out + "/Photo.jpg";
        Server server([dest](const Request &req) {
            if (!req.api())
                atomicWrite(dest, "Existing file");
            return normal(req);
        });
        QCOMPARE(runJob(server)["failed"].toInt(), 1);
        QCOMPARE(read(dest), "Existing file");
        QDir folder(opt.out + "/.komunejo");
        auto parts = folder.entryList({"*.part"});
        QCOMPARE(parts.size(), 1);
        QCOMPARE(read(folder.filePath(parts.first())), data);
    }

#ifndef Q_OS_WIN
    void symlinks() {
        Server server(normal);
        auto existing = temp->filePath("existing");
        atomicWrite(existing, "Existing file");
        QVERIFY(QDir().mkpath(opt.out));
        QVERIFY(QFile::link(existing, opt.out + "/Photo.jpg"));
        opt.overwrite = true;
        QCOMPARE(runJob(server)["failed"].toInt(), 1);
        QCOMPARE(read(existing), "Existing file");
        QVERIFY(QFile::link(existing, opt.out + "/.komunejo/metadata"));
        QVERIFY(QFile::remove(opt.out + "/Photo.jpg"));
        opt.metadata = true;
        QCOMPARE(runJob(server)["failed"].toInt(), 1);
        QCOMPARE(read(existing), "Existing file");
    }
#endif

    void badRangeAndRedirect() {
        Server first([](const Request &req) { return req.api() ? pages() : Response{data.left(10)}; });
        QCOMPARE(runJob(first)["failed"].toInt(), 1);
        Server invalid([](const Request &req) {
            return req.api() ? pages() : Response{data, 206, "Content-Range: bytes 0-410/411\r\n"};
        });
        QCOMPARE(runJob(invalid)["failed"].toInt(), 1);
        QVERIFY(!QFileInfo::exists(opt.out + "/Photo.jpg"));
        Server redirect(
            [](const Request &) { return Response{{}, 302, "Location: https://example.org/\r\n"}; });
        QCOMPARE(runJob(redirect)["failed"].toInt(), 1);
        QCOMPARE(redirect.requests().size(), 1);
        Server rejected([](const Request &req) { return req.api() ? pages() : Response{{}, 416}; });
        QCOMPARE(runJob(rejected)["failed"].toInt(), 1);
        QVERIFY(QDir(opt.out + "/.komunejo").entryList({"*.part"}).isEmpty());
    }

    void retriesAndAgent() {
        int calls = 0;
        Server server([&calls](const Request &) {
            if (++calls == 1)
                return Response{{}, 429, "Retry-After: 6\r\n"};
            if (calls == 2)
                return Response{R"({"error":{"code":"maxlag","info":"busy"}})"};
            return pages();
        });
        opt.retries = 2;
        opt.dryRun = true;
        auto stats = runJob(server);
        QCOMPARE(stats["found"].toInt(), 1);
        QVERIFY(stats["seconds"].toDouble() >= 16);
        QCOMPARE(server.requests().size(), 3);
        for (const auto &req : server.requests()) {
            QVERIFY(req.headers.contains(contact.toUtf8()));
            QVERIFY(req.headers.contains("Komunejo/" KOMUNEJO_VERSION));
            QVERIFY(req.headers.contains("commons.wikimedia.org"));
            QCOMPARE(req.param("maxlag"), "5");
        }
        QCOMPARE(events[1]["event"].toString(), "retry");
        QCOMPARE(events[2]["event"].toString(), "retry");
        QCOMPARE(retryAfter("Sun, 06 Nov 1994 08:49:37 GMT"), 0.);
        QCOMPARE(retryAfter("12"), 12.);
        QVERIFY(retryAfter("Fri, 01 Jan 2100 00:00:00 GMT") > 0);
    }

    void lockAndStop() {
        opt.dryRun = true;
        Server server(normal);
        stop = true;
        QVERIFY(runJob(server)["cancelled"].toBool());
        QVERIFY(server.requests().isEmpty());
        stop = false;
        auto checkLock = [&](const QJsonObject &event) {
            if (event["event"] != "scan")
                return;
            QVERIFY_EXCEPTION_THROWN(runJob(server), Error);
            QProcess process;
            process.start(executable, {"--contact", contact, "-n", "Category:Foo"});
            QVERIFY(process.waitForFinished(5000));
            QCOMPARE(process.exitCode(), 2);
            QVERIFY(process.readAllStandardError().contains("Komunejo is already running a job"));
        };
        run({source("Page")}, opt, checkLock, stop, server.factory());
        QCOMPARE(runJob(server)["found"].toInt(), 1);
    }

    void cancelInFlight() {
        Server server([](const Request &) { return Response{{}, 200, {}, 5000}; });
        QTimer::singleShot(100, this, [this] { stop = true; });
        auto stats = runJob(server);
        QVERIFY(stats["cancelled"].toBool());
        QVERIFY(stats["seconds"].toDouble() < 3);
        QCOMPARE(stats["failed"].toInt(), 0);
    }

    void concurrentTransfers() {
        QElapsedTimer start;
        std::atomic_bool overlap{false};
        Server server([&](const Request &req) {
            if (req.api())
                return pages({page("A.jpg"), page("B.jpg")});
            if (!start.isValid())
                start.start();
            else
                overlap = start.elapsed() < 1000;
            return Response{data, 200, {}, 1000};
        });
        auto stats = runJob(server);
        QCOMPARE(stats["downloaded"].toInt(), 2);
        QCOMPARE(stats["bytes"].toInteger(), data.size() * 2);
        QVERIFY(overlap.load());
    }

    void sharedSpeed() {
        auto payload = QByteArray(62500, 'x');
        opt.mbps = 1;
        Server server([payload](const Request &req) {
            if (req.api())
                return pages(
                    {page("A.jpg", "image/jpeg", payload), page("B.jpg", "image/jpeg", payload)});
            return Response{payload};
        });
        auto stats = runJob(server);
        QCOMPARE(stats["downloaded"].toInt(), 2);
        QVERIFY(stats["seconds"].toDouble() >= 1);
    }

    void cli() {
        Server server(normal);
        QString output, errors;
        QTextStream out(&output), err(&errors);
        auto cmd = [&](QStringList args) {
            args.prepend("komunejo");
            return command(args, out, err, {}, server.factory());
        };
        QCOMPARE(cmd({"--contact", contact, "--save-contact"}), 0);
        QCOMPARE(defaultContact(), contact);
        QCOMPARE(cmd({"-n", "Category:X", "--outfolder", opt.out, "--json"}), 0);
        auto lines = output.trimmed().split('\n');
        QStringList names;
        for (const auto &line : lines)
            names.append(QJsonDocument::fromJson(line.toUtf8()).object()["event"].toString());
        QCOMPARE(names, QStringList({"scan", "found", "summary"}));
        QVERIFY(!QFileInfo::exists(opt.out));
        QVERIFY(errors.isEmpty());
        output.clear();
        QCOMPARE(cmd({"--image", "photo.jpg", "-nq", "--ext", "*.jpg"}), 0);
        QVERIFY(output.startsWith("Photo.jpg\t3840×2160\t411 B\t"));
        QVERIFY(errors.isEmpty());
        QCOMPARE(cmd({"-r", "--depth", "1", "Foo"}), 2);
        QCOMPARE(cmd({"--json", "-q", "Foo"}), 2);
        QCOMPARE(cmd({"--limit", "x", "Foo"}), 2);
        QCOMPARE(cmd({"--mbps", "nan", "Foo"}), 2);
        QCOMPARE(server.requests().size(), 2);
        QProcess process;
        process.start(executable, {"--contact", contact, "海|"});
        QVERIFY(process.waitForFinished(5000));
        QCOMPARE(process.exitCode(), 2);
        QVERIFY(process.readAllStandardError().contains("Invalid wiki title: '海|'"));
    }

#ifdef KOMUNEJO_GUI
    void gui() {
        QVERIFY(QFile::exists(":/komunejo.svg"));
        QSettings::setDefaultFormat(QSettings::IniFormat);
        QSettings::setPath(QSettings::IniFormat, QSettings::UserScope, temp->path());
        QSettings previous(QSettings::IniFormat, QSettings::UserScope, "WikiFetch", "WikiFetch");
        previous.setValue("depth", 3);
        previous.sync();
        Server server(normal);
        Window win({source("File:Photo.jpg")}, opt.out, contact, server.factory());
        win.show();
        QCoreApplication::processEvents();
        auto input = win.findChild<QPlainTextEdit *>();
        auto advanced = win.findChild<QToolButton *>("advanced");
        auto depth = win.findChild<QSpinBox *>("depth");
        auto recursive = win.findChild<QCheckBox *>("recursive");
        auto table = win.findChild<QTableWidget *>();
        QVERIFY(!depth->isVisible());
        QCOMPARE(depth->value(), 3);
        int height = input->height();
        input->appendPlainText("File:Another.jpg");
        QVERIFY(input->height() > height);
        input->setPlainText("File:Photo.jpg");
        advanced->click();
        QVERIFY(depth->isVisible());
        recursive->setChecked(true);
        depth->setValue(2);
        advanced->click();
        QVERIFY(!depth->isVisible());
        QVERIFY(win.findChild<QLabel *>("activeOptions")->text().contains("Depth 2"));
        for (auto state : QStringList{"Matched", "Downloaded", "Verified"}) {
            auto btn = win.findChild<QPushButton *>(state == "Matched" ? "preview" : "download");
            btn->click();
            QTRY_VERIFY_WITH_TIMEOUT(btn->isEnabled(), 4000);
            QCOMPARE(table->rowCount(), 1);
            QCOMPARE(table->item(0, 3)->text(), state);
            QVERIFY(!win.findChild<QProgressBar *>()->isVisible());
        }
        win.close();
        Window restored({}, {}, contact, server.factory());
        QCOMPARE(restored.findChild<QSpinBox *>("depth")->value(), 2);
        QVERIFY(restored.findChild<QCheckBox *>("recursive")->isChecked());
        QCOMPARE(restored.findChild<QPlainTextEdit *>()->toPlainText(), "File:Photo.jpg");
        restored.show();
        QVERIFY(!restored.findChild<QSpinBox *>("depth")->isVisible());
        restored.findChild<QPushButton *>("preview")->click();
        restored.close();
        QTRY_VERIFY_WITH_TIMEOUT(!restored.isVisible(), 4000);
    }
#endif
};

#ifdef KOMUNEJO_GUI
QTEST_MAIN(Tests)
#else
QTEST_GUILESS_MAIN(Tests)
#endif
#include "tests.moc"
