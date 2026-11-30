/**
 * SPDX-FileCopyrightText: 2026 KDE Connect Hotkeys contributors
 * SPDX-License-Identifier: GPL-2.0-only OR GPL-3.0-only OR LicenseRef-KDE-Accepted-GPL
 */

#include "wifiqrcode.h"

#include <algorithm>
#include <vector>

#include <QByteArray>
#include <QPainter>

namespace
{
using Bytes = std::vector<unsigned char>;

void appendBits(std::vector<bool> &bits, unsigned int value, int count)
{
    for (int shift = count - 1; shift >= 0; --shift) {
        bits.push_back(((value >> shift) & 1U) != 0U);
    }
}

unsigned char reedSolomonMultiply(unsigned char left, unsigned char right)
{
    unsigned int result = 0;
    unsigned int value = left;
    for (int bit = 0; bit < 8; ++bit) {
        if (((right >> bit) & 1U) != 0U) {
            result ^= value;
        }
        value = (value << 1) ^ ((value >> 7) * 0x11DU);
    }
    return static_cast<unsigned char>(result);
}

Bytes reedSolomonDivisor(int degree)
{
    Bytes result(static_cast<size_t>(degree), 0);
    result.back() = 1;
    unsigned char root = 1;
    for (int index = 0; index < degree; ++index) {
        for (int coefficient = 0; coefficient < degree; ++coefficient) {
            result[size_t(coefficient)] = reedSolomonMultiply(result[size_t(coefficient)], root);
            if (coefficient + 1 < degree) {
                result[size_t(coefficient)] ^= result[size_t(coefficient + 1)];
            }
        }
        root = reedSolomonMultiply(root, 0x02);
    }
    return result;
}

Bytes reedSolomonRemainder(const Bytes &data, int degree)
{
    const Bytes divisor = reedSolomonDivisor(degree);
    Bytes result(static_cast<size_t>(degree), 0);
    for (unsigned char value : data) {
        const unsigned char factor = value ^ result.front();
        std::move(result.begin() + 1, result.end(), result.begin());
        result.back() = 0;
        for (int index = 0; index < degree; ++index) {
            result[size_t(index)] ^= reedSolomonMultiply(divisor[size_t(index)], factor);
        }
    }
    return result;
}

struct VersionInfo {
    int version;
    int dataCodewords;
    int errorCodewordsPerBlock;
    std::vector<int> blockDataLengths;
};

VersionInfo selectVersion(int byteCount)
{
    if (byteCount <= 106) {
        return {5, 108, 26, {108}};
    }
    if (byteCount <= 271) {
        return {10, 274, 18, {68, 68, 69, 69}};
    }
    return {};
}

Bytes dataCodewords(const QByteArray &payload, const VersionInfo &info)
{
    std::vector<bool> bits;
    appendBits(bits, 0x4, 4); // Byte mode.
    appendBits(bits, unsigned(payload.size()), info.version < 10 ? 8 : 16);
    for (const char byte : payload) {
        appendBits(bits, static_cast<unsigned char>(byte), 8);
    }
    const int capacityBits = info.dataCodewords * 8;
    appendBits(bits, 0, std::min(4, capacityBits - int(bits.size())));
    while ((bits.size() & 7U) != 0U) {
        bits.push_back(false);
    }

    Bytes result;
    result.reserve(size_t(info.dataCodewords));
    for (size_t offset = 0; offset < bits.size(); offset += 8) {
        unsigned char value = 0;
        for (int bit = 0; bit < 8; ++bit) {
            value = static_cast<unsigned char>((value << 1) | (bits[offset + size_t(bit)] ? 1 : 0));
        }
        result.push_back(value);
    }
    for (unsigned char pad = 0xEC; int(result.size()) < info.dataCodewords; pad ^= 0xEC ^ 0x11) {
        result.push_back(pad);
    }
    return result;
}

Bytes interleavedCodewords(const Bytes &data, const VersionInfo &info)
{
    std::vector<Bytes> blocks;
    std::vector<Bytes> eccBlocks;
    size_t offset = 0;
    for (const int length : info.blockDataLengths) {
        blocks.emplace_back(data.begin() + qptrdiff(offset), data.begin() + qptrdiff(offset + size_t(length)));
        eccBlocks.push_back(reedSolomonRemainder(blocks.back(), info.errorCodewordsPerBlock));
        offset += size_t(length);
    }

    Bytes result;
    const int longest = *std::max_element(info.blockDataLengths.cbegin(), info.blockDataLengths.cend());
    for (int index = 0; index < longest; ++index) {
        for (const Bytes &block : blocks) {
            if (index < int(block.size())) {
                result.push_back(block[size_t(index)]);
            }
        }
    }
    for (int index = 0; index < info.errorCodewordsPerBlock; ++index) {
        for (const Bytes &block : eccBlocks) {
            result.push_back(block[size_t(index)]);
        }
    }
    return result;
}

class Matrix
{
public:
    explicit Matrix(int version)
        : m_version(version)
        , m_size(version * 4 + 17)
        , m_modules(size_t(m_size), std::vector<bool>(size_t(m_size), false))
        , m_function(size_t(m_size), std::vector<bool>(size_t(m_size), false))
    {
        drawFunctionPatterns();
    }

    void drawCodewords(const Bytes &data)
    {
        int bitIndex = 0;
        bool upward = true;
        for (int right = m_size - 1; right >= 1; right -= 2) {
            if (right == 6) {
                right = 5;
            }
            for (int vertical = 0; vertical < m_size; ++vertical) {
                const int y = upward ? m_size - 1 - vertical : vertical;
                for (int offset = 0; offset < 2; ++offset) {
                    const int x = right - offset;
                    if (m_function[size_t(y)][size_t(x)]) {
                        continue;
                    }
                    if (bitIndex < int(data.size() * 8)) {
                        m_modules[size_t(y)][size_t(x)] = ((data[size_t(bitIndex >> 3)] >> (7 - (bitIndex & 7))) & 1U) != 0U;
                        ++bitIndex;
                    }
                }
            }
            upward = !upward;
        }

        // Mask 0 is deterministic and valid. The restrained content size of a
        // Wi-Fi credential payload leaves ample finder contrast for scanners.
        for (int y = 0; y < m_size; ++y) {
            for (int x = 0; x < m_size; ++x) {
                if (!m_function[size_t(y)][size_t(x)] && ((x + y) & 1) == 0) {
                    m_modules[size_t(y)][size_t(x)] = !m_modules[size_t(y)][size_t(x)];
                }
            }
        }
        drawFormatBits();
    }

    QImage render(int requestedPixels) const
    {
        constexpr int quietZone = 4;
        const int modules = m_size + quietZone * 2;
        const int scale = std::max(1, requestedPixels / modules);
        QImage image(modules * scale, modules * scale, QImage::Format_RGB32);
        image.fill(Qt::white);
        QPainter painter(&image);
        painter.setPen(Qt::NoPen);
        painter.setBrush(Qt::black);
        for (int y = 0; y < m_size; ++y) {
            for (int x = 0; x < m_size; ++x) {
                if (m_modules[size_t(y)][size_t(x)]) {
                    painter.drawRect((x + quietZone) * scale, (y + quietZone) * scale, scale, scale);
                }
            }
        }
        return image;
    }

private:
    void setFunction(int x, int y, bool black)
    {
        if (x < 0 || y < 0 || x >= m_size || y >= m_size) {
            return;
        }
        m_modules[size_t(y)][size_t(x)] = black;
        m_function[size_t(y)][size_t(x)] = true;
    }

    void drawFinder(int centerX, int centerY)
    {
        for (int y = -4; y <= 4; ++y) {
            for (int x = -4; x <= 4; ++x) {
                const int distance = std::max(std::abs(x), std::abs(y));
                setFunction(centerX + x, centerY + y, distance != 2 && distance != 4);
            }
        }
    }

    void drawAlignment(int centerX, int centerY)
    {
        for (int y = -2; y <= 2; ++y) {
            for (int x = -2; x <= 2; ++x) {
                setFunction(centerX + x, centerY + y, std::max(std::abs(x), std::abs(y)) != 1);
            }
        }
    }

    void drawFunctionPatterns()
    {
        for (int index = 0; index < m_size; ++index) {
            setFunction(6, index, (index & 1) == 0);
            setFunction(index, 6, (index & 1) == 0);
        }
        drawFinder(3, 3);
        drawFinder(m_size - 4, 3);
        drawFinder(3, m_size - 4);

        const std::vector<int> alignments = m_version == 5 ? std::vector<int>{6, 30} : std::vector<int>{6, 28, 50};
        for (size_t y = 0; y < alignments.size(); ++y) {
            for (size_t x = 0; x < alignments.size(); ++x) {
                const bool overlapsFinder = (x == 0 && y == 0) || (x == 0 && y + 1 == alignments.size())
                    || (x + 1 == alignments.size() && y == 0);
                if (!overlapsFinder) {
                    drawAlignment(alignments[x], alignments[y]);
                }
            }
        }
        drawFormatBits();
        if (m_version >= 7) {
            int remainder = m_version;
            for (int bit = 0; bit < 12; ++bit) {
                remainder = (remainder << 1) ^ ((remainder >> 11) * 0x1F25);
            }
            const int value = (m_version << 12) | remainder;
            for (int bit = 0; bit < 18; ++bit) {
                const bool black = ((value >> bit) & 1) != 0;
                const int a = m_size - 11 + bit % 3;
                const int b = bit / 3;
                setFunction(a, b, black);
                setFunction(b, a, black);
            }
        }
    }

    void drawFormatBits()
    {
        constexpr int mask = 0;
        const int data = (1 << 3) | mask; // Error correction level L.
        int remainder = data;
        for (int bit = 0; bit < 10; ++bit) {
            remainder = (remainder << 1) ^ ((remainder >> 9) * 0x537);
        }
        const int value = ((data << 10) | remainder) ^ 0x5412;
        const auto color = [value](int bit) { return ((value >> bit) & 1) != 0; };
        for (int bit = 0; bit <= 5; ++bit) {
            setFunction(8, bit, color(bit));
        }
        setFunction(8, 7, color(6));
        setFunction(8, 8, color(7));
        setFunction(7, 8, color(8));
        for (int bit = 9; bit < 15; ++bit) {
            setFunction(14 - bit, 8, color(bit));
        }
        for (int bit = 0; bit < 8; ++bit) {
            setFunction(m_size - 1 - bit, 8, color(bit));
        }
        for (int bit = 8; bit < 15; ++bit) {
            setFunction(8, m_size - 15 + bit, color(bit));
        }
        setFunction(8, m_size - 8, true);
    }

    int m_version;
    int m_size;
    std::vector<std::vector<bool>> m_modules;
    std::vector<std::vector<bool>> m_function;
};
}

QImage WifiQrCode::create(const QString &payload, int requestedPixels, QString *error)
{
    const QByteArray bytes = payload.toUtf8();
    const VersionInfo version = selectVersion(bytes.size());
    if (version.version == 0) {
        if (error) {
            *error = QStringLiteral("无线名称或密码过长，无法生成二维码");
        }
        return {};
    }
    Matrix matrix(version.version);
    matrix.drawCodewords(interleavedCodewords(dataCodewords(bytes, version), version));
    return matrix.render(requestedPixels);
}

QString WifiQrCode::escapeField(const QString &text)
{
    QString escaped;
    escaped.reserve(text.size());
    for (const QChar character : text) {
        if (character == QLatin1Char('\\') || character == QLatin1Char(';') || character == QLatin1Char(',') || character == QLatin1Char(':')) {
            escaped += QLatin1Char('\\');
        }
        escaped += character;
    }
    return escaped;
}
