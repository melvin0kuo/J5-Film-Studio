#!/bin/zsh
set -eu

source_dir="${0:A:h}"
resources_dir="${1:?Pass the directory created by prepare_template.py}"
app="${2:?Pass the destination .app path}"
contents="${app}/Contents"

mkdir -p "${contents}/MacOS" "${contents}/Resources"
cp -X "${source_dir}/Info.plist" "${contents}/Info.plist"
for version in 1 2; do
    cp -X "${source_dir}/Defaults-v${version}.json" "${contents}/Resources/Defaults-v${version}.json"
done
for file in Firmware.template Template.json XorTables.dat Defaults.json Reference.jpg; do
    cp -X "${resources_dir}/${file}" "${contents}/Resources/${file}"
done

xcrun swiftc -O -swift-version 5 -parse-as-library -target arm64-apple-macosx14.0 \
    "${source_dir}/Studio.swift" "${source_dir}/Firmware.swift" "${source_dir}/Preview.swift" \
    -o "${contents}/MacOS/J5FilmStudio"
codesign --force --sign - "${app}"
codesign --verify --strict "${app}"
