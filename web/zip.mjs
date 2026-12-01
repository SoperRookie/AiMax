// A minimal ZIP writer for exporting a project: files are stored uncompressed
// (images and videos are compressed already) and streamed one at a time, so a
// large project never sits in memory.
import {createReadStream} from 'node:fs';
import {stat} from 'node:fs/promises';

const CRC_TABLE = new Uint32Array(256).map((_, index) => {
  let value = index;
  for (let bit = 0; bit < 8; bit += 1) value = value & 1 ? 0xedb88320 ^ (value >>> 1) : value >>> 1;
  return value >>> 0;
});

export function crc32(buffer, seed = 0) {
  let crc = ~seed >>> 0;
  for (let index = 0; index < buffer.length; index += 1) crc = CRC_TABLE[(crc ^ buffer[index]) & 0xff] ^ (crc >>> 8);
  return ~crc >>> 0;
}

async function fileCrc(filePath) {
  let crc = 0;
  for await (const chunk of createReadStream(filePath)) crc = crc32(chunk, crc);
  return crc;
}

function dosDateTime(date) {
  const time = (date.getHours() << 11) | (date.getMinutes() << 5) | (date.getSeconds() >> 1);
  const day = (Math.max(date.getFullYear(), 1980) - 1980) << 9 | (date.getMonth() + 1) << 5 | date.getDate();
  return {time, day};
}

function write(output, buffer) {
  return new Promise((resolve, reject) => {
    output.write(buffer, (error) => (error ? reject(error) : resolve()));
  });
}

const LIMIT = 0xffffffff;

/**
 * Write `files` ([{name, path}], names with forward slashes) to `output` as a ZIP archive.
 * Does not end the stream. Returns the number of bytes written.
 */
export async function writeZip(output, files) {
  if (files.length > 0xffff) throw new Error('Too many files to export in one archive');
  const entries = [];
  let offset = 0;
  for (const file of files) {
    const info = await stat(file.path);
    const name = Buffer.from(file.name, 'utf8');
    if (info.size > LIMIT || offset + info.size > LIMIT) throw new Error('The project is too large to export as one archive (4 GB limit)');
    const crc = await fileCrc(file.path);
    const {time, day} = dosDateTime(info.mtime);
    const header = Buffer.alloc(30);
    header.writeUInt32LE(0x04034b50, 0);
    header.writeUInt16LE(20, 4); // version needed
    header.writeUInt16LE(0x0800, 6); // names are UTF-8
    header.writeUInt16LE(0, 8); // stored
    header.writeUInt16LE(time, 10);
    header.writeUInt16LE(day, 12);
    header.writeUInt32LE(crc, 14);
    header.writeUInt32LE(info.size, 18);
    header.writeUInt32LE(info.size, 22);
    header.writeUInt16LE(name.length, 26);
    await write(output, Buffer.concat([header, name]));
    let written = 0;
    for await (const chunk of createReadStream(file.path)) {
      written += chunk.length;
      await write(output, chunk);
    }
    if (written !== info.size) throw new Error(`${file.name} changed while it was being exported`);
    entries.push({name, crc, size: info.size, time, day, offset});
    offset += 30 + name.length + info.size;
  }
  const directoryStart = offset;
  for (const entry of entries) {
    const record = Buffer.alloc(46);
    record.writeUInt32LE(0x02014b50, 0);
    record.writeUInt16LE(20, 4); // version made by
    record.writeUInt16LE(20, 6);
    record.writeUInt16LE(0x0800, 8);
    record.writeUInt16LE(0, 10);
    record.writeUInt16LE(entry.time, 12);
    record.writeUInt16LE(entry.day, 14);
    record.writeUInt32LE(entry.crc, 16);
    record.writeUInt32LE(entry.size, 20);
    record.writeUInt32LE(entry.size, 24);
    record.writeUInt16LE(entry.name.length, 28);
    record.writeUInt32LE(entry.offset, 42);
    await write(output, Buffer.concat([record, entry.name]));
    offset += 46 + entry.name.length;
  }
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(entries.length, 8);
  end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(offset - directoryStart, 12);
  end.writeUInt32LE(directoryStart, 16);
  await write(output, end);
  return offset + 22;
}
