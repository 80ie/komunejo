#include "cli.h"
#include <QCommandLineParser>
#include <QElapsedTimer>
#include <QJsonDocument>
#include <csignal>
#ifdef Q_OS_WIN
#include <io.h>
#else
#include <unistd.h>
#endif

namespace komunejo {
static bool terminal(FILE *file) {
#ifdef Q_OS_WIN
    return _isatty(_fileno(file));
#else
    return isatty(fileno(file));
#endif
}

static void configure(QCommandLineParser &parser) {
    parser.setApplicationDescription(
        "Download original Wikimedia images and verify their SHA-1 checksums.");
    parser.addHelpOption();
    parser.addVersionOption();
    parser.addPositionalArgument("SOURCE", "Wiki URL, Category:title, File:name, or page title.",
                                 "[SOURCE...]");
    parser.addOptions(
        {{"gui", "Open sources and output folder using GUI settings."},
         {{"c", "category"}, "Category name (repeatable).", "name"},
         {{"p", "page"}, "Images used on a page (repeatable).", "title"},
         {"image", "Single filename, with or without File: (repeatable).", "name"},
         {{"f", "list", "file"}, "UTF-8 filenames or wiki URLs, one per line (- for stdin).", "path"},
         {{"d", "domain"}, "Project for bare titles (default commons.wikimedia.org).", "host", Commons},
         {{"r", "recursive"}, "Follow all subcategories, avoiding cycles."},
         {"depth", "Subcategory levels (default 0, direct files only).", "levels", "0"},
         {{"l", "limit"}, "Maximum unique matches (0 for unlimited).", "count", "0"},
         {"ext", "Comma-separated extensions, e.g. jpg,jpeg,png.", "list"},
         {"min-width", "Minimum image width.", "px", "0"},
         {"min-height", "Minimum image height.", "px", "0"},
         {"max-mb", "Maximum size per file in decimal MB (0 for unlimited).", "MB", "0"},
         {{"o", "output", "outfolder"},
          "Destination (default ./<title> for a page or category, otherwise ./Wikimedia).",
          "path"},
         {{"j", "jobs"}, "Parallel media transfers, 1 or 2 (default 2).", "count", "2"},
         {"mbps", "Combined speed limit, 0.1–25 Mbps (default 24).", "rate", "24"},
         {"retries", "Retries per request (default 4).", "count", "4"},
         {"overwrite", "Replace differing files only after verifying the new copy."},
         {{"m", "metadata"}, "Save credit and license JSON under .komunejo/metadata/."},
         {{"n", "dry-run"}, "List matching images without writing downloads."},
         {"contact", "Public email or profile URL for Wikimedia (or KOMUNEJO_CONTACT).", "contact"},
         {"save-contact", "Remember --contact for both CLI and GUI."},
         {"json", "Stream newline-delimited JSON events to stdout."},
         {{"q", "quiet"}, "Only show errors and dry-run results."}});
}

static void report(const QJsonObject &event, bool quiet, QTextStream &out, QTextStream &err) {
    auto kind = event["event"].toString();
    auto name = event["name"].toString();
    auto detail = event["detail"].toString();
    if (kind == "failed")
        err << "Error · " << name << " · " << detail << Qt::endl;
    else if (kind == "found")
        out << name << '\t' << event["width"].toInt() << "×" << event["height"].toInt() << '\t'
            << human(event["size"].toDouble()) << '\t' << event["url"].toString() << Qt::endl;
    else if (!quiet && kind == "summary")
        err << (event["cancelled"].toBool() ? "Stopped" : "Finished") << " · " << event["found"].toInt()
            << " matched (" << human(event["size"].toDouble()) << "), " << event["downloaded"].toInt()
            << " downloaded, " << event["verified"].toInt() << " already verified, "
            << event["failed"].toInt() << " failed · " << human(event["bytes"].toDouble())
            << " received in " << event["seconds"].toDouble() << "s" << Qt::endl;
    else if (!quiet && (kind == "scan" || kind == "retry" || kind == "downloaded" || kind == "verified"))
        err << kind.left(1).toUpper() << kind.mid(1) << " · " << name
            << (detail.isEmpty() ? "" : " " + detail) << Qt::endl;
}

static std::atomic_bool stop;
static_assert(std::atomic_bool::is_always_lock_free);
static void interrupt(int) {
    stop = true;
}

int command(const QStringList &args, QTextStream &out, QTextStream &err, const Launch &launch,
            const ManagerFactory &factory) {
    QCommandLineParser parser;
    configure(parser);
    try {
        if (!parser.parse(args))
            throw Error(parser.errorText());
        if (parser.isSet("help") || parser.isSet("help-all")) {
            out << parser.helpText()
                << "\nExamples:\n  komunejo Category:Birds --depth 1 --limit 30 --dry-run\n"
                << "  komunejo -c 'Maps of Vancouver' -r --ext jpg,png -o maps\n"
                << "  komunejo https://en.wikipedia.org/wiki/Sea_otter File:Example.jpg\n"
                << "  komunejo --list titles.txt --metadata --json > events.jsonl\n"
                << "  komunejo --gui\n";
            return 0;
        }
        if (parser.isSet("version")) {
            out << "Komunejo " KOMUNEJO_VERSION << Qt::endl;
            return 0;
        }
        auto integer = [&](const QString &key) {
            bool ok;
            int value = parser.value(key).toInt(&ok);
            if (!ok)
                throw Error("Expected an integer for --" + key);
            return value;
        };
        auto number = [&](const QString &key) {
            bool ok;
            double value = parser.value(key).toDouble(&ok);
            if (!ok)
                throw Error("Expected a number for --" + key);
            return value;
        };
        bool json = parser.isSet("json"), quiet = parser.isSet("quiet");
        if (json && quiet)
            throw Error("--json and --quiet are mutually exclusive");
        if (parser.isSet("recursive") && parser.isSet("depth"))
            throw Error("--recursive and --depth are mutually exclusive");
        Options opt;
        opt.contact = parser.isSet("contact") ? parser.value("contact") : defaultContact();
        opt.out = expandPath(parser.value("output"));
        opt.depth = integer("depth");
        if (opt.depth < 0)
            throw Error("use --recursive for unlimited depth");
        if (parser.isSet("recursive"))
            opt.depth = -1;
        opt.limit = integer("limit");
        opt.extensions = parser.value("ext");
        opt.minWidth = integer("min-width");
        opt.minHeight = integer("min-height");
        opt.maxMb = number("max-mb");
        opt.jobs = integer("jobs");
        opt.mbps = number("mbps");
        opt.retries = integer("retries");
        opt.dryRun = parser.isSet("dry-run");
        opt.metadata = parser.isSet("metadata");
        opt.overwrite = parser.isSet("overwrite");
        if (parser.isSet("save-contact"))
            saveContact(opt.contact);
        QList<Source> sources;
        auto host = parser.value("domain");
        auto append = [&](const QStringList &values, std::optional<Kind> kind = {}) {
            for (const auto &value : values)
                sources.append(source(value, host, kind));
        };
        append(parser.positionalArguments());
        append(parser.values("category"), Kind::Category);
        append(parser.values("page"), Kind::Page);
        append(parser.values("image"), Kind::File);
        for (const auto &path : parser.values("list"))
            sources.append(readList(path, host));
        if (parser.isSet("gui")) {
            if (!launch)
                throw Error("This build has no GUI. Rebuild with KOMUNEJO_GUI=ON.");
            return launch(sources, opt);
        }
        if (sources.isEmpty()) {
            if (parser.isSet("save-contact"))
                return 0;
            throw Error("provide a source or use --gui");
        }
        if (opt.contact.isEmpty() && terminal(stdin) && !json && !quiet) {
            err << "Wikimedia requests a contact in the User-Agent. Saved locally for the GUI and CLI.\n"
                << "Public profile URL or email: " << Qt::flush;
            opt.contact = QTextStream(stdin).readLine().trimmed();
            saveContact(opt.contact);
        }
        if (opt.out.isEmpty()) {
            const auto &first = sources.first();
            opt.out = sources.size() == 1 && first.kind != Kind::File
                          ? safeName(first.title.mid(first.title.indexOf(':') + 1))
                          : "Wikimedia";
        }
        bool interactive = terminal(stderr) && !json && !quiet && !opt.dryRun;
        bool progress = false;
        QElapsedTimer timer;
        timer.start();
        stop = false;
        std::signal(SIGINT, interrupt);
        std::signal(SIGTERM, interrupt);
        auto stats = run(
            sources, opt,
            [&](const QJsonObject &event) {
                auto kind = event["event"].toString();
                if (interactive && kind == "traffic") {
                    double bytes = event["bytes"].toDouble();
                    err << '\r' << human(bytes) << " received · "
                        << human(bytes / std::max(0.1, timer.elapsed() / 1000.)) << "/s average"
                        << Qt::flush;
                    progress = true;
                    return;
                }
                if (progress && kind != "downloading" && kind != "found") {
                    err << "\r\033[K";
                    progress = false;
                }
                if (json)
                    out << QString::fromUtf8(QJsonDocument(event).toJson(QJsonDocument::Compact))
                        << Qt::endl;
                else if (opt.dryRun || kind != "found")
                    report(event, quiet, out, err);
            },
            stop, factory);
        return stats["cancelled"].toBool() ? 130 : int(stats["failed"].toInt() != 0);
    } catch (const std::exception &e) {
        err << "komunejo: error: " << QString::fromUtf8(e.what()) << Qt::endl;
        return 2;
    }
}
} // namespace komunejo
