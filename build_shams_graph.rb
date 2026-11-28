require 'csv'
require 'json'

# Snapshot of included citations; rebuild when the reviewed inclusion file changes.
source = File.join(__dir__, 'pilot-output/citations/shams/shams-citations.csv')
verses = {}
rows = CSV.read(source, headers: true).map do |row|
  ref = row.fetch('reference')
  raise "Invalid reference: #{ref}" unless ref.match?(/\A[1-9]\d*:[1-9]\d*\z/)
  url = row.fetch('url')
  raise "Unexpected poem URL: #{url}" unless url.start_with?('https://ganjoor.net/moulavi/shams/')
  verse = {name: row.fetch('surah_name'), ar: row.fetch('arabic'), fa: row.fetch('fooladvand')}
  raise "Conflicting verse text: #{ref}" if verses.key?(ref) && verses[ref] != verse
  verses[ref] = verse
  path = url.split('/')
  label = case path[-2]
          when 'ghazalsh' then "غزل #{Integer(path[-1].delete_prefix('sh'))}"
          when 'robaeesh' then "رباعی #{Integer(path[-1].delete_prefix('sh'))}"
          else path[-2..-1].join('/')
          end
  {p: row.fetch('poem_id'), c: Integer(row.fetch('couplet_index')), r: ref,
   label: label, url: url, h: JSON.parse(row.fetch('hemistichs')), span: row.fetch('verified_span')}
end
raise 'Empty graph' if rows.empty?
raise 'Duplicate couplet link' unless rows.map { |r| [r[:p], r[:c], r[:r]] }.uniq.size == rows.size
raise 'Invalid couplet' unless rows.all? { |r| r[:c] >= 0 && r[:h].size == 2 && r[:h].all? { |h| h.is_a?(String) && !h.empty? } }
data = JSON.generate(verses: verses, rows: rows).gsub('<', '\\u003c')
path = File.join(__dir__, 'shams-quran-graph.html')
html = File.read(path)
html = html.sub(/(<script type="application\/json" id="sq-data">).*?(<\/script>)/m) { "#{$1}#{data}#{$2}" }
raise 'Graph exceeds inline limit' if html.bytesize > 1_048_576
raise 'Data embedding failed' unless JSON.parse(html.match(/id="sq-data">(.*?)<\/script>/m)[1])['rows'].size == rows.size
File.write(path, html)
puts "Built #{rows.size} links, #{rows.map { |r| r[:p] }.uniq.size} poems, #{verses.size} Quran verses (#{html.bytesize} bytes)"
